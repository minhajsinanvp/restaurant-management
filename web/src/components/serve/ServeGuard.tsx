"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { getSessionUser, getToken } from "@/lib/api";

/** Guard for /serve — SERVER duty staff only, no admin sidebar. */
export function ServeGuard({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const [ready, setReady] = useState(false);

  useEffect(() => {
    if (!getToken()) {
      router.replace("/serve/login");
      return;
    }
    const user = getSessionUser();
    const duty = (user?.duty || "").toUpperCase();
    const role = (user?.role || "").toUpperCase();
    if (role === "ADMIN" || role === "SUPERADMIN") {
      router.replace("/admin/orders");
      return;
    }
    if (duty !== "SERVER") {
      router.replace("/serve/login");
      return;
    }
    setReady(true);
  }, [router]);

  if (!ready) return null;
  return <>{children}</>;
}
