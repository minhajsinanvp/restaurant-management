"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { useKdsSession } from "@/lib/useKdsSession";

export default function HomePage() {
  const router = useRouter();
  const session = useKdsSession();

  useEffect(() => {
    if (!session.ready) return;
    router.replace(session.token ? "/board" : "/login");
  }, [router, session.ready, session.token]);

  return <main className="main muted">Opening KDS…</main>;
}
