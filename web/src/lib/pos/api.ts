import { tenantSlugFromHost } from "../tenantHost";
import { clearSession, getSession } from "./session";

const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE?.replace(/\/$/, "") ||
  "http://127.0.0.1:8000/api/v1";

export type Envelope<T> = {
  ok: boolean;
  data: T;
  meta?: { request_id?: string };
  error?: { code: string; message: string; details?: unknown };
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
};

export async function api<T>(path: string, opts: RequestOpts = {}): Promise<T> {
  const session = getSession();
  const slug = opts.slug ?? session.slug ?? tenantSlugFromHost();
  const token = opts.token ?? session.token;
  const headers: Record<string, string> = {
    Accept: "application/json",
    "Content-Type": "application/json",
  };
  if (slug) headers["X-Tenant-Slug"] = slug;
  const branchId = session.branchId;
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
    const code = payload.error?.code || "http_error";
    const message = payload.error?.message || res.statusText;
    const invalidToken =
      opts.auth !== false &&
      (res.status === 401 ||
        (res.status === 403 && /invalid token/i.test(message)));
    if (invalidToken) {
      clearSession();
    }
    throw new ApiError(res.status, code, message);
  }
  return payload.data;
}

export { API_BASE };
