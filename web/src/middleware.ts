import { NextRequest, NextResponse } from "next/server";

import { tenantSlugFromHost } from "@/lib/tenantHost";

/**
 * Cafe subdomain `/` → the shop's public page (docs/v2/types/shop-page.md), served from
 * `/shop` by a rewrite so the URL stays `/`. When the page is off, `/shop` itself
 * redirects to `/admin/login`, so staff still land on login.
 */
export function middleware(request: NextRequest) {
  const host = request.headers.get("host") || "";
  const slug = tenantSlugFromHost(host);
  if (!slug) return NextResponse.next();

  if (request.nextUrl.pathname === "/") {
    const url = request.nextUrl.clone();
    url.pathname = "/shop";
    return NextResponse.rewrite(url);
  }

  return NextResponse.next();
}

export const config = {
  matcher: ["/"],
};
