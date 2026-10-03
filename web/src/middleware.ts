import { NextRequest, NextResponse } from "next/server";

import { tenantSlugFromHost } from "@/lib/tenantHost";

/** Cafe subdomain `/` → admin login (enquiry only when shop missing, via login gate). */
export function middleware(request: NextRequest) {
  const host = request.headers.get("host") || "";
  const slug = tenantSlugFromHost(host);
  if (!slug) return NextResponse.next();

  if (request.nextUrl.pathname === "/") {
    const url = request.nextUrl.clone();
    url.pathname = "/admin/login";
    return NextResponse.redirect(url);
  }

  return NextResponse.next();
}

export const config = {
  matcher: ["/"],
};
