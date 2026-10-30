"use client";

import { Suspense, useEffect } from "react";
import { useRouter, useSearchParams } from "next/navigation";

import { AdminListSkeleton } from "@/components/admin/AdminListSkeleton";
import { AdminTabs } from "@/components/admin/AdminTabs";
import { AllOrdersPanel } from "@/components/admin/AllOrdersPanel";
import { OpenOrdersPanel } from "@/components/admin/OpenOrdersPanel";
import { ordersTabFromSearch, ordersTabHref, type OrdersTab } from "@/lib/admin/ordersHistory";
import { useAdminSession } from "@/lib/admin/useAdminSession";
import { useTenantFeatures } from "@/lib/admin/useTenantFeatures";

/**
 * Admin → Orders (reporting.md § Orders history "UI"): All orders (default, cards of every
 * order of the period) · Open now (the floor right now, `?tab=open`). Read-only.
 */
export default function OrdersPage() {
  // useSearchParams needs a Suspense boundary, or `next build` refuses the static page.
  return (
    <Suspense fallback={<AdminListSkeleton label="Loading orders…" />}>
      <OrdersTabs />
    </Suspense>
  );
}

function OrdersTabs() {
  const router = useRouter();
  const search = useSearchParams();
  const session = useAdminSession();
  const signedIn = session.ready && !!session.token;
  // A card opens its bill in Bills & refunds: only when that page is on for the shop.
  const shop = useTenantFeatures(signedIn);
  const query = search.toString();
  const tab = ordersTabFromSearch(query);

  useEffect(() => {
    if (session.ready && !session.token) router.replace("/admin/login");
  }, [router, session.ready, session.token]);

  function pickTab(next: OrdersTab) {
    if (next === tab) return;
    router.replace(ordersTabHref(next, query), { scroll: false });
  }

  return (
    <>
      <AdminTabs<OrdersTab>
        className="orders-tabs"
        label="Orders"
        value={tab}
        onChange={pickTab}
        tabs={[
          { id: "all", label: "All orders" },
          { id: "open", label: "Open now" },
        ]}
      />
      <div role="tabpanel" aria-labelledby={`admin-tab-${tab}`}>
        {tab === "open" ? (
          <OpenOrdersPanel />
        ) : (
          <AllOrdersPanel enabled={signedIn} billLinks={shop.has("billing.bills")} />
        )}
      </div>
    </>
  );
}
