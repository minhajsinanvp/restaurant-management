"use client";

import { SurfaceError, type BoundaryError } from "@/components/system/SurfaceError";

/** KDS screen crashed: retry, or go back to the board. */
export default function KdsError({ error, reset }: { error: BoundaryError; reset: () => void }) {
  return <SurfaceError error={error} reset={reset} surface="kds" />;
}
