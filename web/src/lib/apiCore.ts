/**
 * Shared pieces of the per-surface API clients (POS / Admin / KDS / Ops).
 * Base URL, error class, friendly messages, and session-expired redirect.
 */
import type { ModuleKey } from "./admin/planModules";
import { MODULE_LABELS } from "./planGates";

/** `localhost`, not 127.0.0.1: another local project may own 127.0.0.1:8000 (TESTING.md). */
const DEV_FALLBACK_API_BASE = "http://localhost:8000/api/v1";

/**
 * API base from `NEXT_PUBLIC_API_BASE` (inlined at build time).
 * The localhost fallback exists only for `next dev`; production builds without
 * the env var talk to same-origin `/api/v1` (reverse proxy) instead of silently
 * pointing at a developer machine.
 */
export const API_BASE: string =
  process.env.NEXT_PUBLIC_API_BASE?.trim().replace(/\/$/, "") ||
  (process.env.NODE_ENV === "development" ? DEV_FALLBACK_API_BASE : "/api/v1");

export const NETWORK_ERROR_MESSAGE =
  "Can't reach MeelMate. Check your internet connection.";
/** Same failure, but the device itself says it has no network. */
export const OFFLINE_MESSAGE =
  "You're offline. Check the Wi-Fi or mobile data, then try again.";
export const SESSION_EXPIRED_MESSAGE =
  "Session expired, please sign in again.";
export const FORBIDDEN_MESSAGE = "You don't have permission for this action.";
export const RATE_LIMITED_MESSAGE =
  "Too many attempts. Please wait a minute and try again.";

/**
 * Account-state refusals (HTTP 403 + `error.code` from the platform API; copy in
 * docs/v2/types/pwa.md § 4).
 * A suspended shop is fully blocked; an expired plan is read-only.
 */
export const TENANT_SUSPENDED = "tenant_suspended";
export const SUBSCRIPTION_EXPIRED = "subscription_expired";
export const TENANT_SUSPENDED_MESSAGE = "This shop is suspended. Contact MeelMate support.";
export const SUBSCRIPTION_EXPIRED_MESSAGE =
  "Your MeelMate plan has ended — you can view data but not make changes. Contact MeelMate to renew.";

const ACCOUNT_STATE_MESSAGES: ReadonlyMap<string, string> = new Map([
  [TENANT_SUSPENDED, TENANT_SUSPENDED_MESSAGE],
  [SUBSCRIPTION_EXPIRED, SUBSCRIPTION_EXPIRED_MESSAGE],
]);

export class ApiError extends Error {
  code: string;
  status: number;
  requestId: string | null;
  /** Server `error.details` (e.g. `{ open_bills: [...] }` on a refused day close). */
  details: unknown;

  constructor(
    status: number,
    code: string,
    message: string,
    requestId: string | null = null,
    details: unknown = null,
  ) {
    super(message);
    this.status = status;
    this.code = code;
    this.requestId = requestId;
    this.details = details;
  }
}

export type ErrorEnvelope = {
  ok?: boolean;
  error?: { code?: string; message?: string; details?: unknown };
  meta?: { request_id?: string } & Record<string, unknown>;
};

/** DRF's default texts — replaced by our friendlier copy. */
const GENERIC_FORBIDDEN = /^(you do not have permission to perform this action\.?|forbidden)$/i;

/**
 * True when the token itself was rejected (→ clear session, go to login).
 * Account-state codes are never token failures: the user stays signed in and sees why.
 */
export function isInvalidTokenResponse(status: number, message: string, code?: string | null): boolean {
  if (code && ACCOUNT_STATE_MESSAGES.has(code)) return false;
  return status === 401 || (status === 403 && /invalid token|token expired/i.test(message));
}

function withRef(message: string, requestId: string | null): string {
  return requestId ? `${message} (Ref: ${requestId})` : message;
}

/** Build the ApiError thrown for a non-OK response. */
export function apiErrorFromResponse(
  status: number,
  statusText: string,
  payload: ErrorEnvelope | null,
  authSent: boolean,
): ApiError {
  const code = payload?.error?.code || "http_error";
  const serverMessage = (payload?.error?.message || statusText || "Request failed").trim();
  const rid = payload?.meta?.request_id;
  const requestId = rid && rid !== "-" ? String(rid) : null;

  let message = serverMessage;
  const accountMessage = ACCOUNT_STATE_MESSAGES.get(code);
  if (accountMessage) {
    message = accountMessage;
  } else if (code === FEATURE_DISABLED) {
    // "Tables is turned off for this shop." says it all; no "no permission" prefix.
    message = serverMessage;
  } else if (status === 429) {
    message = RATE_LIMITED_MESSAGE;
  } else if (authSent && isInvalidTokenResponse(status, serverMessage, code)) {
    message = SESSION_EXPIRED_MESSAGE;
  } else if (status === 403) {
    message = GENERIC_FORBIDDEN.test(serverMessage)
      ? FORBIDDEN_MESSAGE
      : `${FORBIDDEN_MESSAGE} ${serverMessage}`;
  }
  const err = new ApiError(status, code, withRef(message, requestId), requestId, payload?.error?.details ?? null);
  announceFeatureDisabled(err);
  return err;
}

// ---- Switched-off modules (plan-modules.md § Error shape) -------------------------------

/** `403 { error: { code: "feature_disabled", details: { module } } }`: the shop's switch is off. */
export const FEATURE_DISABLED = "feature_disabled";

/** Window event every surface client raises for a `feature_disabled` answer (detail: module key). */
export const FEATURE_DISABLED_EVENT = "meelmate:feature-disabled";

/** Every switch key (the shop side cannot read the ops catalog, `GET /ops/modules/`). */
const MODULE_KEYS: ReadonlySet<string> = new Set(Object.keys(MODULE_LABELS));

function isModuleKey(value: unknown): value is ModuleKey {
  return typeof value === "string" && MODULE_KEYS.has(value);
}

/**
 * The switched-off module an API error names (`details.module`), else null. Any page can use
 * it to show `PlanModuleUnavailable` instead of the raw error.
 */
export function featureDisabledModule(err: unknown): ModuleKey | null {
  if (!(err instanceof ApiError) || err.status !== 403 || err.code !== FEATURE_DISABLED) return null;
  const details = err.details;
  if (!details || typeof details !== "object") return null;
  const mod = (details as { module?: unknown }).module;
  return isModuleKey(mod) ? mod : null;
}

/** True for a 403 `feature_disabled` (whether or not it names a known module). */
export function isFeatureDisabled(err: unknown): err is ApiError {
  return err instanceof ApiError && err.status === 403 && err.code === FEATURE_DISABLED;
}

/** Tell the shared features store (and any open screen) that the server refused a module. */
function announceFeatureDisabled(err: ApiError): void {
  const mod = featureDisabledModule(err);
  if (!mod || typeof window === "undefined") return;
  window.dispatchEvent(new CustomEvent<ModuleKey>(FEATURE_DISABLED_EVENT, { detail: mod }));
}

/** Listen for `feature_disabled` answers from any API client; returns the unsubscribe. */
export function onFeatureDisabled(listener: (module: ModuleKey) => void): () => void {
  if (typeof window === "undefined") return () => {};
  const handler = (ev: Event) => {
    const mod = (ev as CustomEvent<unknown>).detail;
    if (isModuleKey(mod)) listener(mod);
  };
  window.addEventListener(FEATURE_DISABLED_EVENT, handler);
  return () => window.removeEventListener(FEATURE_DISABLED_EVENT, handler);
}

/** Error code a protected endpoint returns when a manager PIN is needed (manager-approval.md). */
export const MANAGER_APPROVAL_REQUIRED = "manager_approval_required";

/** True when the server refused the call until a manager approves (see lib/managerApproval.ts). */
export function isManagerApprovalRequired(err: unknown): boolean {
  return err instanceof ApiError && err.status === 403 && err.code === MANAGER_APPROVAL_REQUIRED;
}

/** Shop suspended or plan expired (see TENANT_SUSPENDED / SUBSCRIPTION_EXPIRED). */
export function isAccountStateError(err: unknown): err is ApiError {
  return err instanceof ApiError && ACCOUNT_STATE_MESSAGES.has(err.code);
}

/** Plan expired: reads still work, writes are refused until renewal. */
export function isReadOnlyAccount(err: unknown): boolean {
  return err instanceof ApiError && err.code === SUBSCRIPTION_EXPIRED;
}

export function networkError(): ApiError {
  const offline = typeof navigator !== "undefined" && navigator.onLine === false;
  return new ApiError(0, "network_error", offline ? OFFLINE_MESSAGE : NETWORK_ERROR_MESSAGE);
}

export function badResponseError(status: number): ApiError {
  if (status === 429) return new ApiError(429, "throttled", RATE_LIMITED_MESSAGE);
  return new ApiError(
    status,
    "bad_response",
    status >= 500
      ? "MeelMate had a problem handling that. Please try again."
      : "Unexpected response from MeelMate. Please try again.",
  );
}

const NOTICE_KEY = "meelmate.auth_notice";

/**
 * Token rejected (expired / revoked / wrong tenant): remember why, then send the
 * user to the surface's login page. The caller clears the stored session.
 */
export function redirectToLoginExpired(loginPath: string): void {
  if (typeof window === "undefined") return;
  try {
    sessionStorage.setItem(NOTICE_KEY, SESSION_EXPIRED_MESSAGE);
  } catch {
    /* private mode */
  }
  if (!window.location.pathname.startsWith(loginPath)) {
    window.location.assign(loginPath);
  }
}

/** Read-and-clear the "session expired" notice for the login page. */
export function consumeAuthNotice(): string | null {
  if (typeof window === "undefined") return null;
  try {
    const msg = sessionStorage.getItem(NOTICE_KEY);
    if (msg) sessionStorage.removeItem(NOTICE_KEY);
    return msg;
  } catch {
    return null;
  }
}

/** Parse a stored JSON user; on corruption return null so callers log out. */
export function parseStoredJson<T>(raw: string | null): { ok: true; value: T | null } | { ok: false } {
  if (!raw) return { ok: true, value: null };
  try {
    const value = JSON.parse(raw) as T;
    if (!value || typeof value !== "object") return { ok: false };
    return { ok: true, value };
  } catch {
    return { ok: false };
  }
}
