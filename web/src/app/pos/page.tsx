"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { loadPosHome, posHomePath, roleCanBill } from "@/lib/pos/quickBill";
import { usePosFeatures } from "@/lib/pos/usePosFeatures";
import { usePosSession } from "@/lib/pos/usePosSession";

/**
 * POS entry: Quick bill, Floor or Open orders (quick-bill.md § Opening), or login. The POS
 * layout's gate has already checked the POS app is on, so the shop's switches are known here
 * (or could not be read at all: then the Floor, the old default).
 */
export default function HomePage() {
  const router = useRouter();
  const session = usePosSession();
  const shop = usePosFeatures();
  const known = shop.status !== "loading";
  const hasTables = shop.features ? shop.has("tables.floor") : null;
  const role = session.user?.role;

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/pos/login");
      return;
    }
    if (!known) return;
    // Waiters may bill unless the shop turned it off; /pos/counter re-checks and sends them home.
    const canBill = roleCanBill(role, true);
    router.replace(posHomePath({ canBill, hasTables, saved: loadPosHome() }));
  }, [hasTables, known, role, router, session.ready, session.token]);

  return <main className="main muted">Opening POS…</main>;
}
