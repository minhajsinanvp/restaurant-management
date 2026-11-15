"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminTabs } from "@/components/admin/AdminTabs";
import { PaySetupPanel } from "@/components/payroll/PaySetupPanel";
import { PayrollSheetPanel } from "@/components/payroll/PayrollSheetPanel";
import { api } from "@/lib/admin/api";
import { useAdminSession } from "@/lib/admin/useAdminSession";
import { PAYROLL_TABS, type PayrollApi, type PayrollTab } from "@/lib/payroll";
import { isOwnerRole } from "@/lib/roles";
import { staffDisplayName } from "@/lib/staffPeople";

/** Admin's client in the shape the payroll helpers take (stable: module level). */
const adminPayrollApi: PayrollApi = { call: (path, opts) => api(path, opts) };

/**
 * Admin › Payroll (payroll.md § Web): Salary sheet | Pay setup. Owner only; the module switch
 * (`hr.payroll`) is checked by the shell like every other page.
 */
export default function AdminPayrollPage() {
  const router = useRouter();
  const session = useAdminSession();
  const [tab, setTab] = useState<PayrollTab>("sheet");
  const [focusStaff, setFocusStaff] = useState<string | null>(null);
  const [shopName, setShopName] = useState("");

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/admin/login");
      return;
    }
    let live = true;
    api<{ name?: string }>("/tenant/me/")
      .then((m) => {
        if (live) setShopName(m.name || "");
      })
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [router, session.ready, session.token]);

  if (!session.ready) return <p className="muted">Loading payroll…</p>;
  if (!isOwnerRole(session.user?.role)) {
    return (
      <section className="panel" role="alert">
        <h2>Payroll is for the shop owner</h2>
        <p className="muted">Ask the owner to set pay and pay salaries.</p>
      </section>
    );
  }

  return (
    <>
      <AdminTabs
        label="Payroll"
        value={tab}
        onChange={(t) => {
          setFocusStaff(null);
          setTab(t);
        }}
        tabs={PAYROLL_TABS}
      />
      {tab === "sheet" ? (
        <PayrollSheetPanel
          client={adminPayrollApi}
          shopName={shopName || session.slug || ""}
          givenBy={staffDisplayName(session.user)}
          onSetPay={(id) => {
            setFocusStaff(id);
            setTab("setup");
          }}
        />
      ) : (
        <PaySetupPanel client={adminPayrollApi} focusStaffId={focusStaff} />
      )}
    </>
  );
}
