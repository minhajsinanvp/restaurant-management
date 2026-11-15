"use client";

import "@/styles/expenses.css";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminTabs } from "@/components/admin/AdminTabs";
import { ExpenseBook, expenseErrorText, type CreateOutcome } from "@/components/expenses/ExpenseBook";
import { ExpenseReportPanel, ThisMonthCard, type BranchOpt } from "@/components/expenses/ExpenseReportPanel";
import { SalarySheetPanel } from "@/components/expenses/SalarySheetPanel";
import { api, apiEnvelope, ApiError } from "@/lib/admin/api";
import { useAdminSession } from "@/lib/admin/useAdminSession";
import { useTenantFeatures } from "@/lib/admin/useTenantFeatures";
import {
  EXPENSES_BASE,
  expenseTabs,
  fetchExpenseSettings,
  type CreatedExpense,
  type ExpenseApi,
  type ExpenseBody,
  type ExpenseSettings,
  type ExpenseTab,
} from "@/lib/expenses";
import { staffLabel } from "@/lib/staffLabel";

/** Admin's client in the shape the shared expense screens use (stable: module level). */
const adminExpenseApi: ExpenseApi = {
  call: (path, opts) => api(path, opts),
  callWithMeta: (path, opts) => apiEnvelope(path, opts),
};

async function createOnline(body: ExpenseBody, clientUuid: string): Promise<CreateOutcome> {
  const data = await api<CreatedExpense>(EXPENSES_BASE, {
    method: "POST",
    body: { ...body, client_uuid: clientUuid },
    headers: { "Idempotency-Key": clientUuid },
  });
  return { kind: "saved", data };
}

type TenantMe = { name?: string; branches?: BranchOpt[] };

/**
 * Admin › Expenses (expenses.md § Web): Book (new expense + today's list), Report (owner /
 * manager) and Salary sheet (owner). Tabs and the Salary type follow `permissions` from
 * `GET /expenses/settings/`, never the role name.
 */
export default function AdminExpensesPage() {
  const router = useRouter();
  const session = useAdminSession();
  const shop = useTenantFeatures(session.ready && !!session.token);
  const [settings, setSettings] = useState<ExpenseSettings | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<ExpenseTab>("book");
  const [me, setMe] = useState<TenantMe>({});
  const [monthKey, setMonthKey] = useState(0);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/admin/login");
      return;
    }
    let live = true;
    fetchExpenseSettings(adminExpenseApi)
      .then((s) => {
        if (live) {
          setSettings(s);
          setError(null);
        }
      })
      .catch((err) => {
        if (!live) return;
        if (err instanceof ApiError && err.status === 401) {
          router.replace("/admin/login");
          return;
        }
        setError(expenseErrorText(err, "Could not open the expenses book"));
      });
    api<TenantMe>("/tenant/me/")
      .then((m) => {
        if (live) setMe(m);
      })
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [router, session.ready, session.token]);

  const tabs = expenseTabs(settings?.permissions);
  const current = tabs.some((t) => t.id === tab) ? tab : "book";
  const branches = shop.has("tenant.branches") ? me.branches ?? [] : [];

  return (
    <>
      {error ? (
        <div className="error" role="alert">
          {error}
        </div>
      ) : null}

      {!settings && !error ? <p className="muted">Loading the expenses book…</p> : null}

      {settings ? (
        <>
          <p className="muted" style={{ margin: "0 0 0.5rem" }}>
            Expenses book
          </p>
          {tabs.length > 1 ? (
            <AdminTabs label="Expenses" value={current} onChange={setTab} tabs={tabs} />
          ) : null}
          {current === "book" ? (
            <ExpenseBook
              client={adminExpenseApi}
              settings={settings}
              create={createOnline}
              shopName={me.name || session.slug || ""}
              givenBy={staffLabel(session.user)}
              onChanged={() => setMonthKey((k) => k + 1)}
              aside={
                settings.permissions.manage ? (
                  <ThisMonthCard key={monthKey} client={adminExpenseApi} today={settings.today} />
                ) : null
              }
            />
          ) : null}
          {current === "report" ? (
            <ExpenseReportPanel client={adminExpenseApi} today={settings.today} branches={branches} />
          ) : null}
          {current === "salary" ? (
            <SalarySheetPanel client={adminExpenseApi} today={settings.today} payrollOn={shop.has("hr.payroll")} />
          ) : null}
        </>
      ) : null}
    </>
  );
}
