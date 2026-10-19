"use client";

import { usePathname } from "next/navigation";

import { AdminShell, type AdminShellMode } from "./AdminShell";

/** Routes under /admin and /superadmin that render without the workbench (sign-in, print slips). */
export function isBareWorkbenchRoute(pathname: string): boolean {
  const path = pathname.replace(/\/+$/, "");
  return (
    path === "/admin/login" ||
    path === "/superadmin/login" ||
    path.startsWith("/admin/bills/credit-note/")
  );
}

/**
 * Mounted once by the /admin and /superadmin layouts, so the header and sidebar
 * stay on screen across navigation — only the page content swaps (loading.tsx
 * covers the gap) instead of the whole screen flashing "Loading…".
 */
export function WorkbenchLayout({
  mode,
  children,
}: {
  mode: AdminShellMode;
  children: React.ReactNode;
}) {
  const pathname = usePathname();
  if (isBareWorkbenchRoute(pathname)) return <>{children}</>;
  return <AdminShell mode={mode}>{children}</AdminShell>;
}
