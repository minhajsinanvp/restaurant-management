"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { getSession } from "@/lib/session";

export default function HomePage() {
  const router = useRouter();

  useEffect(() => {
    const { token } = getSession();
    router.replace(token ? "/floor" : "/login");
  }, [router]);

  return <main className="main muted">Opening POS…</main>;
}
