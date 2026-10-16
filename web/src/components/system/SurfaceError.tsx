"use client";

import { useRouter } from "next/navigation";
import { startTransition, useEffect, useState } from "react";

import { ApiError } from "@/lib/apiCore";
import { reportError } from "@/lib/monitoring";

import { StatusPage } from "./StatusPage";
import { surfaceHome, type SurfaceKey } from "./surfaceHome";

export type BoundaryError = Error & { digest?: string };

function useOnline(): boolean {
  const [online, setOnline] = useState(true);
  useEffect(() => {
    const update = () => setOnline(navigator.onLine);
    update();
    window.addEventListener("online", update);
    window.addEventListener("offline", update);
    return () => {
      window.removeEventListener("online", update);
      window.removeEventListener("offline", update);
    };
  }, []);
  return online;
}

/**
 * Body of every segment `error.tsx`: friendly copy, retry, a way back to the
 * surface's home, and a support reference. Reports to Sentry when enabled.
 */
export function SurfaceError({
  error,
  reset,
  surface,
}: {
  error: BoundaryError;
  reset: () => void;
  surface: SurfaceKey;
}) {
  const router = useRouter();
  const online = useOnline();
  const home = surfaceHome(surface);

  useEffect(() => {
    reportError(error, { surface, digest: error.digest });
  }, [error, surface]);

  const retry = () => {
    // Re-fetch the server parts of the segment, then re-render it.
    startTransition(() => {
      router.refresh();
      reset();
    });
  };

  const apiError = error instanceof ApiError ? error : null;
  const title = !online ? "You're offline" : apiError ? "That didn't work" : "Something went wrong";
  const message = !online ? (
    <p>
      Check the Wi-Fi or mobile data, then try again.
      {surface === "pos" ? " Orders and payments already queued on this device are kept." : null}
    </p>
  ) : apiError ? (
    // ApiError messages are already written for staff (and carry the request ref).
    <p>{apiError.message}</p>
  ) : (
    <p>This screen hit an unexpected problem. Try again; if it keeps happening, contact MeelMate support.</p>
  );

  return (
    <StatusPage
      eyebrow="Error"
      title={title}
      message={message}
      reference={apiError ? null : error.digest ?? null}
      primary={{ label: "Try again", onClick: retry }}
      secondary={{ label: home.label, href: home.href }}
      tone={home.tone}
    />
  );
}
