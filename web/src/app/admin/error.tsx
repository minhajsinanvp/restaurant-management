"use client";

import { SurfaceError, type BoundaryError } from "@/components/system/SurfaceError";

/** Admin screen crashed: retry, or go back to the dashboard. */
export default function AdminError({ error, reset }: { error: BoundaryError; reset: () => void }) {
  return <SurfaceError error={error} reset={reset} surface="admin" />;
}
