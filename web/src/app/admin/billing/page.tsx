"use client";

import { useEffect } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { AdminGuard } from "@/components/admin/AdminGuard";

/** Old /admin/billing URLs land on Dashboard → Billing tab. */
function BillingRedirectInner() {
  const router = useRouter();
  const searchParams = useSearchParams();

  useEffect(() => {
    const qs = new URLSearchParams();
    qs.set("tab", "billing");
    const table = searchParams.get("table");
    if (table) qs.set("table", table);
    router.replace(`/admin?${qs.toString()}`);
  }, [router, searchParams]);

  return (
    <AdminGuard>
      <p className="meta-line">Opening billing…</p>
    </AdminGuard>
  );
}

export default function BillingPage() {
  return (
    <Suspense
      fallback={
        <AdminGuard>
          <p className="meta-line">Opening billing…</p>
        </AdminGuard>
      }
    >
      <BillingRedirectInner />
    </Suspense>
  );
}
