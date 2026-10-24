"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { hasPlanFeature } from "@/lib/planGates";
import { api } from "@/lib/pos/api";
import { loadPosHome, posHomePath, roleCanBill } from "@/lib/pos/quickBill";
import { getSession } from "@/lib/pos/session";

/** POS entry: Quick bill or Floor (quick-bill.md § Opening), or login. */
export default function HomePage() {
  const router = useRouter();

  useEffect(() => {
    const { token, user } = getSession();
    if (!token) {
      router.replace("/pos/login");
      return;
    }
    // Waiters may bill unless the shop turned it off; /pos/counter re-checks and sends them back.
    const canBill = roleCanBill(user?.role, true);
    const saved = loadPosHome();
    if (!canBill || saved) {
      router.replace(posHomePath({ canBill, hasTables: null, saved }));
      return;
    }
    let cancelled = false;
    void api<{ features?: string[] }>("/tenant/me/")
      .then((me) => (me.features ? hasPlanFeature(me.features, "tables.floor") : null))
      .catch(() => null)
      .then((hasTables) => {
        if (!cancelled) router.replace(posHomePath({ canBill, hasTables, saved: null }));
      });
    return () => {
      cancelled = true;
    };
  }, [router]);

  return <main className="main muted">Opening POS…</main>;
}
