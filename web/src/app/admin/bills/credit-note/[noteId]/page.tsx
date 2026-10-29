"use client";

import { useParams, useRouter } from "next/navigation";
import { useEffect } from "react";

import { CreditNoteSlip } from "@/components/bills/CreditNoteSlip";
import { PlanModuleUnavailable } from "@/components/PlanModuleUnavailable";
import { api } from "@/lib/admin/api";
import { useAdminSession } from "@/lib/admin/useAdminSession";
import { useTenantFeatures } from "@/lib/admin/useTenantFeatures";
import { featuresForAdminPath } from "@/lib/planGates";

/**
 * Printable credit note from Admin (same slip as POS). A print page without the admin shell,
 * so it checks the Bills and refunds switch itself (plan-modules.md § UI gating).
 */
export default function AdminCreditNotePage() {
  const params = useParams<{ noteId: string }>();
  const router = useRouter();
  const session = useAdminSession();
  const signedIn = session.ready && !!session.token;
  const shop = useTenantFeatures(signedIn);
  const gate = shop.page(featuresForAdminPath("/admin/bills/credit-note"));

  useEffect(() => {
    if (session.ready && !session.token) router.replace("/admin/login");
  }, [router, session.ready, session.token]);

  if (!signedIn) return null;
  if (gate.state === "checking") {
    return (
      <p className="muted" role="status" style={{ padding: "1rem" }}>
        Loading…
      </p>
    );
  }
  if (gate.state === "off") {
    return (
      <main className="main">
        <PlanModuleUnavailable product="admin" feature={gate.feature} layout="panel" />
      </main>
    );
  }
  return <CreditNoteSlip api={api} noteId={params.noteId} backHref="/admin/bills" />;
}
