"use client";

import { SurfaceError, type BoundaryError } from "@/components/system/SurfaceError";

/** POS screen crashed: retry, or go back to the floor. */
export default function PosError({ error, reset }: { error: BoundaryError; reset: () => void }) {
  return <SurfaceError error={error} reset={reset} surface="pos" />;
}
