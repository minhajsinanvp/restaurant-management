import {
  API_BASE,
  ApiError,
  apiErrorFromResponse,
  badResponseError,
  isInvalidTokenResponse,
  networkError,
  redirectToLoginExpired,
} from "../apiCore";
import { filenameFromContentDisposition } from "../download";
import { tenantSlugFromHost } from "../tenantHost";
import { clearOpsSession, getOpsSession } from "./ops-session";
import { forgetRememberedGets, rememberedRead } from "./rememberedGets";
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
  /**
   * GET only: show the last answer at once and refresh it quietly (lib/admin/rememberedGets.ts).
   * Not for money lists (bills, payments, day close, reports).
   */
  remember?: boolean;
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

/**
 * Tenant, branch, extra and auth headers for one request of a surface (admin / ops).
 * `base` holds Accept / Content-Type; `opts.headers` go on top, auth last.
 */
function surfaceHeaders(
  opts: Omit<RequestOpts, "body">,
  base: Record<string, string>,
): { kind: "admin" | "ops"; headers: Record<string, string>; authSent: boolean } {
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
  const headers: Record<string, string> = { ...base };
  if (slug) headers["X-Tenant-Slug"] = slug;
  const branchId = kind === "admin" ? adminSession.branchId : null;
  if (branchId) headers["X-Branch-Id"] = branchId;
  const authSent = opts.auth !== false && !!token;
  if (opts.headers) Object.assign(headers, opts.headers);
  if (authSent) {
    headers.Authorization = `Token ${token}`;
  }
  return { kind, headers, authSent };
}

async function requestEnvelope<T>(
  path: string,
  opts: RequestOpts = {},
): Promise<Envelope<T>> {
  const { kind, headers, authSent } = surfaceHeaders(opts, {
    Accept: "application/json",
    "Content-Type": "application/json",
  });
  const method = (opts.method || "GET").toUpperCase();
  const send = () => sendEnvelope<T>(path, method, opts.body, kind, headers, authSent);

  if (method !== "GET") {
    // A write changes what lists show: forget them, also once it's done (a quiet refresh may
    // have read the old rows meanwhile).
    forgetRememberedGets();
    try {
      return await send();
    } finally {
      forgetRememberedGets();
    }
  }
  if (opts.remember) {
    // Per sign-in, shop and branch (the headers carry all three).
    return rememberedRead(`${kind} ${JSON.stringify(headers)} ${path}`, send);
  }
  return send();
}

async function sendEnvelope<T>(
  path: string,
  method: string,
  body: unknown,
  kind: "admin" | "ops",
  headers: Record<string, string>,
  authSent: boolean,
): Promise<Envelope<T>> {
  const res = await fetch(`${API_BASE}${path}`, {
    method,
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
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
  // Upload never took extra headers; keep it that way (the browser sets the boundary).
  const { kind, headers, authSent } = surfaceHeaders(
    { ...opts, headers: undefined },
    { Accept: "application/json" },
  );
  forgetRememberedGets();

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
  forgetRememberedGets();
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

/** A file the API sent (CSV export): its bytes and the server's filename, when it gave one. */
export type DownloadedFile = { blob: Blob; filename: string | null; contentType: string };

/**
 * GET a file (e.g. `?export=daily` CSV) with the surface's auth / tenant headers. Errors still
 * come back as the JSON envelope, so they turn into the same {@link ApiError} (with its Ref).
 * The filename is read from `Content-Disposition` (see lib/download.ts).
 */
export async function apiDownload(
  path: string,
  opts: Omit<RequestOpts, "body" | "method"> = {},
): Promise<DownloadedFile> {
  const { kind, headers, authSent } = surfaceHeaders(opts, {
    Accept: "text/csv, application/octet-stream, application/json;q=0.5",
  });

  const res = await fetch(`${API_BASE}${path}`, { method: "GET", headers }).catch(() => {
    throw networkError();
  });

  const contentType = res.headers.get("Content-Type") || "";
  if (!res.ok || contentType.includes("application/json")) {
    let payload: Envelope<unknown> | null = null;
    try {
      payload = (await res.json()) as Envelope<unknown>;
    } catch {
      throw badResponseError(res.status);
    }
    if (res.ok && payload.ok) {
      // A JSON success where a file was expected (older API without the export).
      throw badResponseError(res.status);
    }
    handleAuthFailure(
      kind,
      authSent,
      res.status,
      payload.error?.message || res.statusText,
      payload.error?.code,
    );
    throw apiErrorFromResponse(res.status, res.statusText, payload, authSent);
  }

  const blob = await res.blob().catch(() => {
    throw badResponseError(res.status);
  });
  return {
    blob,
    filename: filenameFromContentDisposition(res.headers.get("Content-Disposition")),
    contentType,
  };
}

export { API_BASE };
