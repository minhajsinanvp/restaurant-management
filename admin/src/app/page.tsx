"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { useAdminSession } from "@/lib/useAdminSession";

export default function HomePage() {
  const router = useRouter();
  const session = useAdminSession();

  useEffect(() => {
    if (!session.ready) return;
    router.replace(session.token ? "/tables" : "/login");
  }, [router, session.ready, session.token]);

  return <main className="main muted">Opening admin…</main>;
}
