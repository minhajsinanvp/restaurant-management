import { tenantSlugFromHost } from "../tenantHost";
import { clearOpsSession, getOpsSession } from "./ops-session";
import { clearSession, getSession } from "./session";

const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE?.replace(/\/$/, "") ||
  "http://127.0.0.1:8000/api/v1";

export type Envelope<T> = {
  ok: boolean;
  data: T;
  meta?: Record<string, unknown>;
  error?: { code: string; message: string };
};

export class ApiError extends Error {
  code: string;
  status: number;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

type RequestOpts = {
  method?: string;
  body?: unknown;
  auth?: boolean;
  slug?: string | null;
  token?: string | null;
  sessionKind?: "admin" | "ops";
};

type UploadOpts = Omit<RequestOpts, "body"> & {
  formData: FormData;
};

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
  if (opts.auth !== false && token) {
    headers.Authorization = `Token ${token}`;
  }

  const res = await fetch(`${API_BASE}${path}`, {
    method: opts.method || "GET",
    headers,
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
  }).catch(() => {
    throw new ApiError(
      0,
      "network_error",
      `Cannot reach API at ${API_BASE}. Is docker compose up?`,
    );
  });

  let payload: Envelope<T> | null = null;
  try {
    payload = (await res.json()) as Envelope<T>;
  } catch {
    throw new ApiError(res.status, "bad_response", "Invalid API response");
  }

  if (!res.ok || !payload.ok) {
    if (res.status === 401 && opts.auth !== false) {
      if (kind === "ops") clearOpsSession();
      else clearSession();
    }
    throw new ApiError(
      res.status,
      payload.error?.code || "http_error",
      payload.error?.message || res.statusText,
    );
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
  if (opts.auth !== false && token) {
    headers.Authorization = `Token ${token}`;
  }

  const res = await fetch(`${API_BASE}${path}`, {
    method: opts.method || "POST",
    headers,
    body: opts.formData,
  }).catch(() => {
    throw new ApiError(
      0,
      "network_error",
      `Cannot reach API at ${API_BASE}. Is docker compose up?`,
    );
  });

  let payload: Envelope<T> | null = null;
  try {
    payload = (await res.json()) as Envelope<T>;
  } catch {
    throw new ApiError(res.status, "bad_response", "Invalid API response");
  }

  if (!res.ok || !payload.ok) {
    if (res.status === 401 && opts.auth !== false) {
      if (kind === "ops") clearOpsSession();
      else clearSession();
    }
    throw new ApiError(
      res.status,
      payload.error?.code || "http_error",
      payload.error?.message || res.statusText,
    );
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
