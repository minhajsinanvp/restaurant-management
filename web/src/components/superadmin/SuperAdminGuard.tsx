"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { getSuperadminToken } from "@/lib/superadmin-api";
import { SuperAdminShell } from "./SuperAdminShell";

export function SuperAdminGuard({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const [ready, setReady] = useState(false);

  useEffect(() => {
    if (!getSuperadminToken()) {
      router.replace("/superadmin/login");
      return;
    }
    setReady(true);
  }, [router]);

  if (!ready) return null;
  return <SuperAdminShell>{children}</SuperAdminShell>;
}
