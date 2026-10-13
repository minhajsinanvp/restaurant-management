/**
 * Shared pieces of the per-surface API clients (POS / Admin / KDS / Ops).
 * Base URL, error class, friendly messages, and session-expired redirect.
 */

const DEV_FALLBACK_API_BASE = "http://127.0.0.1:8000/api/v1";

/**
 * API base from `NEXT_PUBLIC_API_BASE` (inlined at build time).
 * The 127.0.0.1 fallback exists only for `next dev`; production builds without
 * the env var talk to same-origin `/api/v1` (reverse proxy) instead of silently
 * pointing at localhost.
 */
export const API_BASE: string =
  process.env.NEXT_PUBLIC_API_BASE?.trim().replace(/\/$/, "") ||
  (process.env.NODE_ENV === "development" ? DEV_FALLBACK_API_BASE : "/api/v1");

export const NETWORK_ERROR_MESSAGE =
  "Can't reach MeelMate. Check your internet connection.";
export const SESSION_EXPIRED_MESSAGE =
  "Session expired, please sign in again.";
export const FORBIDDEN_MESSAGE = "You don't have permission for this action.";
export const RATE_LIMITED_MESSAGE =
  "Too many attempts. Please wait a minute and try again.";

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

export function isInvalidTokenResponse(status: number, message: string): boolean {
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
  if (status === 429) {
    message = RATE_LIMITED_MESSAGE;
  } else if (authSent && isInvalidTokenResponse(status, serverMessage)) {
    message = SESSION_EXPIRED_MESSAGE;
  } else if (status === 403) {
    message = GENERIC_FORBIDDEN.test(serverMessage)
      ? FORBIDDEN_MESSAGE
      : `${FORBIDDEN_MESSAGE} ${serverMessage}`;
  }
  return new ApiError(status, code, withRef(message, requestId), requestId, payload?.error?.details ?? null);
}

/** Error code a protected endpoint returns when a manager PIN is needed (manager-approval.md). */
export const MANAGER_APPROVAL_REQUIRED = "manager_approval_required";

/** True when the server refused the call until a manager approves (see lib/managerApproval.ts). */
export function isManagerApprovalRequired(err: unknown): boolean {
  return err instanceof ApiError && err.status === 403 && err.code === MANAGER_APPROVAL_REQUIRED;
}

export function networkError(): ApiError {
  return new ApiError(0, "network_error", NETWORK_ERROR_MESSAGE);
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
