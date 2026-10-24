"use client";

import Image from "next/image";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { BillHistory } from "@/components/bills/BillHistory";
import { OfflineBanner } from "@/components/pos/OfflineBanner";
import { api, apiWithMeta } from "@/lib/pos/api";
import { brand } from "@/lib/pos/brand";
import { pageModuleOffMessage, usePosFeatures } from "@/lib/pos/usePosFeatures";
import { usePosSession } from "@/lib/pos/usePosSession";
import { staffLabel } from "@/lib/staffLabel";

/** POS bill history: search, receipt, reprint (DUPLICATE), refund / credit note. */
export default function PosBillsPage() {
  const router = useRouter();
  const session = usePosSession();
  const role = session.user?.role || "";
  const allowed = ["owner", "manager", "cashier"].includes(role);
  const shop = usePosFeatures(session.ready && !!session.token);

  useEffect(() => {
    if (session.ready && !session.token) router.replace("/pos/login");
  }, [router, session.ready, session.token]);

  return (
    <div className="app-shell">
      <OfflineBanner />
      <header className="topbar">
        <div className="brand-lockup">
          <Image src={brand.logoSrc} alt="" width={36} height={36} />
          <div>
            <strong>{brand.name}</strong>
            <span>Bills · {session.ready ? staffLabel(session.user) : "…"}</span>
          </div>
        </div>
        <Link className="btn btn-ghost" href="/pos/floor">
          Back to floor
        </Link>
      </header>
      <main className="main">
        {!session.ready ? null : !shop.has("billing.bills") ? (
          <div className="error" role="alert">
            {pageModuleOffMessage("Bills & refunds")}
          </div>
        ) : allowed ? (
          <BillHistory api={api} apiMeta={apiWithMeta} surface="pos" />
        ) : (
          <div className="error" role="alert">
            Bill history is for cashiers and managers. Ask a cashier or manager.
          </div>
        )}
      </main>
    </div>
  );
}
