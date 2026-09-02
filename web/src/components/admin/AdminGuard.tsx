"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { getSessionUser, getToken } from "@/lib/api";
import { AdminShell } from "./AdminShell";

export function AdminGuard({
  children,
  searchPlaceholder,
}: {
  children: React.ReactNode;
  searchPlaceholder?: string;
}) {
  const router = useRouter();
  const [ready, setReady] = useState(false);

  useEffect(() => {
    if (!getToken()) {
      router.replace("/login");
      return;
    }
    const user = getSessionUser();
    if (user?.role === "STAFF" && (user.duty || "").toUpperCase() === "SERVER") {
      router.replace("/serve");
      return;
    }
    setReady(true);
  }, [router]);

  if (!ready) return null;
  return <AdminShell searchPlaceholder={searchPlaceholder}>{children}</AdminShell>;
}
