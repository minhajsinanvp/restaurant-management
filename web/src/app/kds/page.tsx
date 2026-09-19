"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { useKdsSession } from "@/lib/kds/useKdsSession";

export default function HomePage() {
  const router = useRouter();
  const session = useKdsSession();

  useEffect(() => {
    if (!session.ready) return;
    router.replace(session.token ? "/kds/board" : "/kds/login");
  }, [router, session.ready, session.token]);

  return <main className="main muted">Opening KDS…</main>;
}
