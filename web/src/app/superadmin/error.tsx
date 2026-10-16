"use client";

import { SurfaceError, type BoundaryError } from "@/components/system/SurfaceError";

/** Superadmin screen crashed: retry, or go back to the overview. */
export default function SuperadminError({ error, reset }: { error: BoundaryError; reset: () => void }) {
  return <SurfaceError error={error} reset={reset} surface="superadmin" />;
}
