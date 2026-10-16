"use client";

import { SurfaceError, type BoundaryError } from "@/components/system/SurfaceError";

/** Fallback for errors outside a surface (hub, enquiry). */
export default function AppError({ error, reset }: { error: BoundaryError; reset: () => void }) {
  return <SurfaceError error={error} reset={reset} surface="hub" />;
}
