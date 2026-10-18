import type { Metadata, Viewport } from "next";
import { unstable_cache } from "next/cache";
import { headers } from "next/headers";
import { notFound, redirect } from "next/navigation";
import { cache } from "react";

import { ShopPageView } from "@/components/shop/ShopPageView";
import { API_BASE } from "@/lib/apiCore";
import {
  parseShopPage,
  resolveShopTarget,
  serverApiBase,
  shopCanonicalUrl,
  shopPageDescription,
  shopPageTitle,
  shopTheme,
  type ShopPageData,
  type ShopPageTarget,
} from "@/lib/shopPage";

import "@fontsource/archivo-narrow/600.css";
import "@fontsource/archivo-narrow/700.css";
import "@fontsource/source-sans-3/400.css";
import "@fontsource/source-sans-3/600.css";
import "@/styles/shop-page.css";

/**
 * Shop public page — docs/v2/types/shop-page.md.
 * `{slug}.meelmate.in/` is rewritten here by middleware.ts; elsewhere (localhost, apex)
 * `/shop?slug=<code>` previews a shop. Page off / unknown shop / API down: a shop host goes
 * to staff login, a preview 404s.
 */

type SearchParams = Promise<Record<string, string | string[] | undefined>>;
type PageProps = { searchParams: SearchParams };

/**
 * The page, or null when it is off / the shop is unknown (API 404). Other failures throw.
 * Not `fetch(..., { next: { revalidate } })`: Next's fetch cache stores only 200s, so a page
 * switched off would keep serving its last 200 forever. Caching the parsed result instead
 * stores "off" too; a thrown error is never cached, so the last good copy rides out API blips.
 */
async function requestShopPage(slug: string): Promise<ShopPageData | null> {
  // Server-only override for builds whose public API base is relative or unreachable from
  // inside the web container (e.g. http://api:8000/api/v1).
  const base = serverApiBase(process.env.API_INTERNAL_BASE, API_BASE);
  if (!base) return null;
  const res = await fetch(`${base}/public/shop-page/`, {
    headers: { Accept: "application/json", "X-Tenant-Slug": slug },
    cache: "no-store",
  });
  if (res.status === 404) return null;
  if (!res.ok) throw new Error(`shop-page API ${res.status} for ${slug}`);
  const body = (await res.json()) as { ok?: boolean; data?: unknown };
  return body.ok ? parseShopPage(body.data) : null;
}

/** Revalidated every 60 s per shop (matches the API's `Cache-Control: max-age=60`). */
const cachedShopPage = unstable_cache(requestShopPage, ["shop-page-v1"], { revalidate: 60 });

/** One lookup per request (page + metadata + viewport). Failure → null (login / 404). */
const fetchShopPage = cache(async (slug: string): Promise<ShopPageData | null> => {
  try {
    return await cachedShopPage(slug);
  } catch {
    return null;
  }
});

type Loaded = { target: ShopPageTarget; data: ShopPageData | null; canonicalUrl: string | null };

async function load(searchParams: SearchParams): Promise<Loaded> {
  const host = (await headers()).get("host");
  const target = resolveShopTarget(host, (await searchParams).slug);
  if (!target.slug) return { target, data: null, canonicalUrl: null };
  const data = await fetchShopPage(target.slug);
  const canonicalUrl = target.onShopHost ? shopCanonicalUrl(target.slug, host) : null;
  return { target, data, canonicalUrl };
}

export async function generateMetadata({ searchParams }: PageProps): Promise<Metadata> {
  const { target, data, canonicalUrl } = await load(searchParams);
  if (!data) return { title: "MeelMate", robots: { index: false, follow: false } };
  const title = shopPageTitle(data);
  const description = shopPageDescription(data);
  return {
    title: { absolute: title },
    description,
    ...(canonicalUrl ? { alternates: { canonical: canonicalUrl } } : {}),
    // Previews (localhost / apex `?slug=`) must not compete with the shop's own address.
    ...(target.onShopHost ? {} : { robots: { index: false, follow: false } }),
    openGraph: {
      type: "website",
      title,
      description,
      siteName: data.name,
      ...(canonicalUrl ? { url: canonicalUrl } : {}),
    },
  };
}

export async function generateViewport({ searchParams }: PageProps): Promise<Viewport> {
  const { data } = await load(searchParams);
  return {
    colorScheme: "light dark",
    ...(data ? { themeColor: shopTheme(data.accent).accentBg } : {}),
  };
}

export default async function ShopPage({ searchParams }: PageProps) {
  const { target, data, canonicalUrl } = await load(searchParams);
  if (!data) {
    // Staff must still reach login on the shop's own address.
    if (target.onShopHost) redirect("/admin/login");
    notFound();
  }
  return <ShopPageView data={data} canonicalUrl={canonicalUrl} />;
}
