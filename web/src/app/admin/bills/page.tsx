"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect } from "react";

import { BillHistory } from "@/components/bills/BillHistory";
import { api, apiEnvelope } from "@/lib/admin/api";
import { billIdFromParam } from "@/lib/admin/ordersHistory";
import { useAdminSession } from "@/lib/admin/useAdminSession";

/**
 * Admin bill history: search, reprint (DUPLICATE), refund / credit note.
 * `?bill=<uuid>` opens that bill (the cards of Orders → All orders link here).
 */
export default function AdminBillsPage() {
  // useSearchParams needs a Suspense boundary, or `next build` refuses the static page.
  return (
    <Suspense fallback={null}>
      <AdminBills />
    </Suspense>
  );
}

function AdminBills() {
  const router = useRouter();
  const session = useAdminSession();
  const initialBillId = billIdFromParam(useSearchParams().get("bill")) ?? undefined;

  useEffect(() => {
    if (session.ready && !session.token) router.replace("/admin/login");
  }, [router, session.ready, session.token]);

  return (
    <>
      {session.ready && session.token ? (
        <BillHistory api={api} apiMeta={apiEnvelope} surface="admin" initialBillId={initialBillId} />
      ) : null}
    </>
  );
}
