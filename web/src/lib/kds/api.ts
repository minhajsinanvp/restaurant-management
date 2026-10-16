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
  meta?: { request_id?: string };
  error?: { code: string; message: string; details?: unknown };
};

export { ApiError };

type RequestOpts = {
  method?: string;
  body?: unknown;
  auth?: boolean;
  slug?: string | null;
};

export async function api<T>(path: string, opts: RequestOpts = {}): Promise<T> {
  const session = getSession();
  const slug = opts.slug ?? session.slug ?? tenantSlugFromHost();
  const token = session.token;
  const headers: Record<string, string> = {
    Accept: "application/json",
    "Content-Type": "application/json",
  };
  if (slug) headers["X-Tenant-Slug"] = slug;
  const authSent = opts.auth !== false && !!token;
  if (authSent) headers.Authorization = `Token ${token}`;

  const res = await fetch(`${API_BASE}${path}`, {
    method: opts.method || "GET",
    headers,
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
  }).catch(() => {
    throw networkError();
  });

  let payload: Envelope<T>;
  try {
    payload = (await res.json()) as Envelope<T>;
  } catch {
    throw badResponseError(res.status);
  }

  if (!res.ok || !payload.ok) {
    if (
      authSent &&
      isInvalidTokenResponse(res.status, payload.error?.message || res.statusText, payload.error?.code)
    ) {
      clearSession();
      redirectToLoginExpired("/kds/login");
    }
    throw apiErrorFromResponse(res.status, res.statusText, payload, authSent);
  }
  return payload.data;
}
