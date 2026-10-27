"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { BillHistory } from "@/components/bills/BillHistory";
import { OfflineBanner } from "@/components/pos/OfflineBanner";
import { PosTopBar } from "@/components/pos/PosTopBar";
import { api, apiWithMeta } from "@/lib/pos/api";
import { pageModuleOffMessage, usePosFeatures } from "@/lib/pos/usePosFeatures";
import { usePosSession } from "@/lib/pos/usePosSession";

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
      <PosTopBar subtitle="Bills" />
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
