import {
  API_BASE,
  ApiError,
  apiErrorFromResponse,
  badResponseError,
  isInvalidTokenResponse,
  networkError,
  redirectToLoginExpired,
} from "../apiCore";
import { tenantSlugFromHost } from "../tenantHost";
import { clearSession, getSession } from "./session";

export type Envelope<T> = {
  ok: boolean;
  data: T;
  meta?: { request_id?: string } & Record<string, unknown>;
  error?: { code: string; message: string; details?: unknown };
};

export { ApiError };

type RequestOpts = {
  method?: string;
  body?: unknown;
  auth?: boolean;
  slug?: string | null;
  token?: string | null;
  /** Extra request headers (e.g. `X-Manager-Approval`, see lib/managerApproval.ts). */
  headers?: Record<string, string>;
  /** Override X-Branch-Id (outbox replays the branch the job was queued on). */
  branchId?: string | null;
};

export async function api<T>(path: string, opts: RequestOpts = {}): Promise<T> {
  return (await apiWithMeta<T>(path, opts)).data;
}

/** Like `api`, plus the envelope's `meta` (e.g. `bill_print_skipped` on settle / close). */
export async function apiWithMeta<T>(
  path: string,
  opts: RequestOpts = {},
): Promise<{ data: T; meta: Record<string, unknown> }> {
  const session = getSession();
  const slug = opts.slug ?? session.slug ?? tenantSlugFromHost();
  const token = opts.token ?? session.token;
  const headers: Record<string, string> = {
    Accept: "application/json",
    "Content-Type": "application/json",
  };
  if (slug) headers["X-Tenant-Slug"] = slug;
  const branchId = opts.branchId !== undefined ? opts.branchId : session.branchId;
  if (branchId) headers["X-Branch-Id"] = branchId;
  const authSent = opts.auth !== false && !!token;
  if (opts.headers) Object.assign(headers, opts.headers);
  if (authSent) {
    headers.Authorization = `Token ${token}`;
  }

  const res = await fetch(`${API_BASE}${path}`, {
    method: opts.method || "GET",
    headers,
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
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
    const serverMessage = payload.error?.message || res.statusText;
    if (authSent && isInvalidTokenResponse(res.status, serverMessage, payload.error?.code)) {
      // Token expired / revoked / wrong tenant. Queued outbox jobs stay on the
      // device and flush only after this same user signs back in.
      clearSession();
      redirectToLoginExpired("/pos/login");
    }
    throw apiErrorFromResponse(res.status, res.statusText, payload, authSent);
  }
  return { data: payload.data, meta: payload.meta ?? {} };
}

export { API_BASE };
