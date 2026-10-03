"use client";

import { AdminShell } from "./AdminShell";

/** Superadmin workbench — same shell/design as shop admin, ops nav + session. */
export function OpsShell({ children }: { children: React.ReactNode }) {
  return <AdminShell mode="ops">{children}</AdminShell>;
}
