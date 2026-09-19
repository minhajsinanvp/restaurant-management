"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { getSession } from "@/lib/pos/session";

export default function HomePage() {
  const router = useRouter();

  useEffect(() => {
    const { token } = getSession();
    router.replace(token ? "/pos/floor" : "/pos/login");
  }, [router]);

  return <main className="main muted">Opening POS…</main>;
}
