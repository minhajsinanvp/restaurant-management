/** Public shop resolve + enquiry submit (no tenant header). */

import { API_BASE, apiErrorFromResponse, badResponseError, networkError } from "./apiCore";

export type ShopResolve = {
  exists: boolean;
  slug: string;
  name: string | null;
  /** Enabled PlanFeature keys when the shop exists. */
  features?: string[];
};

export type EnquiryPayload = {
  requested_slug: string;
  business_name: string;
  contact_name: string;
  phone: string;
  email?: string;
  message?: string;
  source_path?: string;
};

export type ShopEnquiry = {
  id: string;
  requested_slug: string;
  business_name: string;
  contact_name: string;
  email: string;
  phone: string;
  message: string;
  source_path: string;
  status: "new" | "contacted" | "converted" | "closed";
  created_at: string;
  updated_at: string;
};

type Envelope<T> = {
  ok: boolean;
  data: T;
  meta?: { request_id?: string };
  error?: { code: string; message: string };
};

async function publicFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      Accept: "application/json",
      "Content-Type": "application/json",
      ...(init?.headers || {}),
    },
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
    throw apiErrorFromResponse(res.status, res.statusText, payload, false);
  }
  return payload.data;
}

export function resolveShop(slug: string): Promise<ShopResolve> {
  const clean = slug.trim().toLowerCase();
  return publicFetch<ShopResolve>(`/public/shops/${encodeURIComponent(clean)}/`);
}

export function submitEnquiry(body: EnquiryPayload): Promise<ShopEnquiry> {
  return publicFetch<ShopEnquiry>("/public/enquiries/", {
    method: "POST",
    body: JSON.stringify(body),
  });
}
