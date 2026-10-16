"use client";

import { usePathname } from "next/navigation";

import { StatusPage } from "./StatusPage";
import { surfaceFromPath, surfaceHome } from "./surfaceHome";

/** 404 body: the "back" link follows the surface the missing URL belongs to. */
export function NotFoundView() {
  const home = surfaceHome(surfaceFromPath(usePathname()));
  return (
    <>
      <title>Page not found · MeelMate</title>
      <StatusPage
        eyebrow="404"
        title="Page not found"
        message={<p>This link is wrong or the page has moved. Check the address, or head back.</p>}
        primary={{ label: home.label, href: home.href }}
        tone={home.tone}
      />
    </>
  );
}
