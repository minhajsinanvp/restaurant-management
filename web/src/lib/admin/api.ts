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
import { clearOpsSession, getOpsSession } from "./ops-session";
import { clearSession, getSession } from "./session";

export type Envelope<T> = {
  ok: boolean;
  data: T;
  meta?: Record<string, unknown>;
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
  sessionKind?: "admin" | "ops";
};

type UploadOpts = Omit<RequestOpts, "body"> & {
  formData: FormData;
};

/** Token rejected → clear that surface's session and go to its login page. */
function handleAuthFailure(
  kind: "admin" | "ops",
  authSent: boolean,
  status: number,
  message: string,
  code?: string,
) {
  if (!authSent || !isInvalidTokenResponse(status, message, code)) return;
  if (kind === "ops") {
    clearOpsSession();
    redirectToLoginExpired("/superadmin/login");
  } else {
    clearSession();
    redirectToLoginExpired("/admin/login");
  }
}

async function requestEnvelope<T>(
  path: string,
  opts: RequestOpts = {},
): Promise<Envelope<T>> {
  const kind = opts.sessionKind || "admin";
  const adminSession = getSession();
  const opsSession = getOpsSession();
  const slug =
    opts.slug !== undefined
      ? opts.slug
      : kind === "ops"
        ? null
        : adminSession.slug ?? tenantSlugFromHost();
  const token =
    opts.token ?? (kind === "ops" ? opsSession.token : adminSession.token);
  const headers: Record<string, string> = {
    Accept: "application/json",
    "Content-Type": "application/json",
  };
  if (slug) headers["X-Tenant-Slug"] = slug;
  const branchId = kind === "admin" ? adminSession.branchId : null;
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
    handleAuthFailure(
      kind,
      authSent,
      res.status,
      payload.error?.message || res.statusText,
      payload.error?.code,
    );
    throw apiErrorFromResponse(res.status, res.statusText, payload, authSent);
  }
  return payload;
}

/** Multipart upload — do not set Content-Type (browser sets boundary). */
export async function apiUpload<T>(
  path: string,
  opts: UploadOpts,
): Promise<T> {
  const kind = opts.sessionKind || "admin";
  const adminSession = getSession();
  const opsSession = getOpsSession();
  const slug =
    opts.slug !== undefined
      ? opts.slug
      : kind === "ops"
        ? null
        : adminSession.slug ?? tenantSlugFromHost();
  const token =
    opts.token ?? (kind === "ops" ? opsSession.token : adminSession.token);
  const headers: Record<string, string> = {
    Accept: "application/json",
  };
  if (slug) headers["X-Tenant-Slug"] = slug;
  const branchId = kind === "admin" ? adminSession.branchId : null;
  if (branchId) headers["X-Branch-Id"] = branchId;
  const authSent = opts.auth !== false && !!token;
  if (authSent) {
    headers.Authorization = `Token ${token}`;
  }

  const res = await fetch(`${API_BASE}${path}`, {
    method: opts.method || "POST",
    headers,
    body: opts.formData,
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
    handleAuthFailure(
      kind,
      authSent,
      res.status,
      payload.error?.message || res.statusText,
      payload.error?.code,
    );
    throw apiErrorFromResponse(res.status, res.statusText, payload, authSent);
  }
  return payload.data;
}

export async function api<T>(path: string, opts: RequestOpts = {}): Promise<T> {
  const payload = await requestEnvelope<T>(path, opts);
  return payload.data;
}

export async function apiEnvelope<T>(
  path: string,
  opts: RequestOpts = {},
): Promise<{ data: T; meta: Record<string, unknown> }> {
  const payload = await requestEnvelope<T>(path, opts);
  return { data: payload.data, meta: payload.meta || {} };
}

export { API_BASE };
