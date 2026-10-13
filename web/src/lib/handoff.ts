/**
 * One-time login handoff codes (docs/v2/types/auth.md § Session handoff).
 *
 * Source: `createHandoffCode` (authenticated) → navigate to `#mmcode=<code>`.
 * Target login page: `takeHandoffCode()` (strips the fragment) → `redeemHandoffArrival`
 * → role check with `canUseSurface` → only then store the session.
 *
 * Browser binding (login CSRF): the source browser keeps a random nonce in a
 * 2-minute cookie on the MeelMate base domain (shared with cafe subdomains) and
 * the server binds the code to it, so a code minted by someone else for their own
 * account cannot be redeemed in this browser.
 */

import {
  API_BASE,
  ApiError,
  apiErrorFromResponse,
  badResponseError,
  networkError,
  type ErrorEnvelope,
} from "@/lib/apiCore";
import { canUseSurface, surfaceDeniedMessage, type StaffSurface } from "@/lib/roles";
import { takeHandoffCode, tenantBaseDomain, tenantSlugFromHost } from "@/lib/tenantHost";

export const HANDOFF_EXPIRED_MESSAGE = "Link expired, please sign in.";

export type HandoffUser = {
  id: string;
  username?: string;
  email: string;
  role: string;
  [key: string]: unknown;
};

export type RedeemedHandoff = {
  slug: string;
  token: string;
  user: HandoffUser;
  branchId: string | null;
};

const BINDING_COOKIE = "mm_handoff_bind";

function cookieAttrs(maxAge: number): string {
  const base = tenantBaseDomain();
  const host = window.location.hostname.toLowerCase();
  const domain = base && (host === base || host.endsWith(`.${base}`)) ? `; Domain=.${base}` : "";
  const secure = window.location.protocol === "https:" ? "; Secure" : "";
  return `; Path=/; Max-Age=${maxAge}; SameSite=Lax${domain}${secure}`;
}

/** New random nonce, stored in the binding cookie; send it with the create call. */
export function newHandoffBinding(): string {
  const bytes = new Uint8Array(24);
  crypto.getRandomValues(bytes);
  const nonce = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
  document.cookie = `${BINDING_COOKIE}=${nonce}${cookieAttrs(120)}`;
  return nonce;
}

/** Read-and-clear the binding cookie on the target page. */
function takeHandoffBinding(): string | null {
  const match = document.cookie.match(new RegExp(`(?:^|; )${BINDING_COOKIE}=([0-9a-f]+)`));
  document.cookie = `${BINDING_COOKIE}=${cookieAttrs(0)}`;
  return match ? match[1] : null;
}

type Envelope<T> = ErrorEnvelope & { ok: boolean; data: T };

async function post<T>(
  path: string,
  body: unknown,
  slug: string,
  token: string | null,
): Promise<T> {
  const headers: Record<string, string> = {
    Accept: "application/json",
    "Content-Type": "application/json",
    "X-Tenant-Slug": slug,
  };
  if (token) headers.Authorization = `Token ${token}`;
  const res = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    headers,
    body: JSON.stringify(body),
  }).catch(() => {
    throw networkError();
  });
  let payload: Envelope<T> | null = null;
  try {
    payload = (await res.json()) as Envelope<T>;
  } catch {
    throw badResponseError(res.status);
  }
  if (!res.ok || !payload.ok) {
    throw apiErrorFromResponse(res.status, res.statusText, payload, !!token);
  }
  return payload.data;
}

/** Signed-in staff → one-time code (60 s) for `surface`. */
export async function createHandoffCode(opts: {
  slug: string;
  token: string;
  surface: StaffSurface;
  branchId?: string | null;
}): Promise<string> {
  const data = await post<{ code: string; expires_in: number }>(
    "/auth/handoff/",
    { surface: opts.surface, binding: newHandoffBinding(), branch_id: opts.branchId ?? null },
    opts.slug,
    opts.token,
  );
  return data.code;
}

export type HandoffArrivalResult =
  | { status: "none" }
  | { status: "ok"; session: RedeemedHandoff }
  | { status: "error"; message: string };

/** The in-flight redemption for this page load (see `redeemHandoffArrival`). */
let pendingArrival: Promise<HandoffArrivalResult> | null = null;

/**
 * Login-page arrival: strip any handoff fragment from the URL, redeem the code
 * and enforce the surface's role rule. Never trusts anything but the server reply.
 *
 * Safe to call more than once while a redemption is in flight (React StrictMode,
 * or an effect that re-runs when a gate resolves): later calls get the SAME
 * promise, not `{status: "none"}`. Otherwise the second run would see "no code",
 * find the previously stored session (e.g. the owner's) and redirect with it,
 * and the handed-off user's session would land under an already-mounted shell
 * still showing the old user.
 */
export function redeemHandoffArrival(surface: StaffSurface): Promise<HandoffArrivalResult> {
  const arrival = takeHandoffCode();
  if (!arrival) return pendingArrival ?? Promise.resolve({ status: "none" });
  const run = redeemArrival(surface, arrival);
  pendingArrival = run;
  void run.finally(() => {
    if (pendingArrival === run) pendingArrival = null;
  });
  return run;
}

/**
 * Store a redeemed handoff session, REPLACING whatever session this surface had
 * (another user's token, user and branch are cleared first), then hard-navigate so
 * every mounted shell/header re-reads the new user.
 */
export function applyHandoffSession(
  session: RedeemedHandoff,
  store: {
    clear: () => void;
    set: (slug: string, token: string, user: HandoffUser) => void;
    setBranchId?: (branchId: string | null) => void;
  },
  nextPath: string,
  navigate: (path: string) => void = (path) => window.location.replace(path),
): void {
  store.clear();
  store.set(session.slug, session.token, session.user);
  store.setBranchId?.(session.branchId);
  navigate(nextPath);
}

async function redeemArrival(
  surface: StaffSurface,
  arrival: { code: string; slug: string | null },
): Promise<HandoffArrivalResult> {
  const binding = takeHandoffBinding();
  const slug = tenantSlugFromHost() || arrival.slug;
  if (!slug || !binding) return { status: "error", message: HANDOFF_EXPIRED_MESSAGE };
  try {
    const data = await post<{
      token: string;
      user: HandoffUser;
      branch_id?: string | null;
    }>("/auth/handoff/redeem/", { code: arrival.code, surface, binding }, slug, null);
    if (!canUseSurface(data.user?.role, surface)) {
      return { status: "error", message: surfaceDeniedMessage(data.user?.role) };
    }
    return {
      status: "ok",
      session: { slug, token: data.token, user: data.user, branchId: data.branch_id ?? null },
    };
  } catch (err) {
    if (err instanceof ApiError && (err.status === 0 || err.status === 429)) {
      return { status: "error", message: err.message };
    }
    return { status: "error", message: HANDOFF_EXPIRED_MESSAGE };
  }
}
