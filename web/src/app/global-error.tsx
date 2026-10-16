"use client";

import { usePathname } from "next/navigation";
import { useEffect } from "react";

import { StatusPage } from "@/components/system/StatusPage";
import { surfaceFromPath, surfaceHome } from "@/components/system/surfaceHome";
import { reportError } from "@/lib/monitoring";

/**
 * Last-resort boundary: the root layout itself failed, so this renders its own
 * <html>/<body> and must not depend on any surface CSS.
 */
export default function GlobalError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  const surface = surfaceFromPath(usePathname());
  const home = surfaceHome(surface);

  useEffect(() => {
    reportError(error, { surface, digest: error.digest, tags: { boundary: "global" } });
  }, [error, surface]);

  return (
    <html lang="en">
      <body style={{ margin: 0 }}>
        <title>Something went wrong · MeelMate</title>
        <StatusPage
          eyebrow="Error"
          title="MeelMate hit a problem"
          message={
            <p>
              The app couldn&apos;t load this screen. Try again; if it keeps happening, contact
              MeelMate support.
            </p>
          }
          reference={error.digest ?? null}
          primary={{ label: "Try again", onClick: reset }}
          secondary={{ label: home.label, href: home.href }}
          tone={home.tone}
        />
      </body>
    </html>
  );
}
