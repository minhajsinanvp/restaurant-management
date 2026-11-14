"use client";

import "@/styles/expenses.css";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { ExpenseBook, expenseErrorText, type CreateOutcome } from "@/components/expenses/ExpenseBook";
import { OfflineBanner } from "@/components/pos/OfflineBanner";
import { PosTopBar } from "@/components/pos/PosTopBar";
import {
  EXPENSES_BASE,
  fetchExpenseSettings,
  type CreatedExpense,
  type ExpenseApi,
  type ExpenseBody,
  type ExpenseSettings,
} from "@/lib/expenses";
import { api, apiWithMeta, ApiError } from "@/lib/pos/api";
import { mutateOrQueue } from "@/lib/pos/offline/mutate";
import { usePosFrame } from "@/lib/pos/posFrame";
import { usePosSession } from "@/lib/pos/usePosSession";
import { staffLabel } from "@/lib/staffLabel";

/** POS client in the shape the shared expense screens use (stable: module level). */
const posExpenseApi: ExpenseApi = {
  call: (path, opts) => api(path, opts),
  callWithMeta: (path, opts) => apiWithMeta(path, opts),
};

/** Online now, or into the offline outbox (Idempotency-Key = client_uuid; offline.md). */
async function createViaOutbox(body: ExpenseBody, clientUuid: string): Promise<CreateOutcome> {
  const res = await mutateOrQueue<CreatedExpense>({
    path: EXPENSES_BASE,
    method: "POST",
    body,
    kind: "expense.create",
    client_uuid: clientUuid,
    scope: "expenses",
  });
  return res.queued ? { kind: "queued" } : { kind: "saved", data: res.data };
}

/**
 * POS › Expenses (expenses.md § Web): the cashier's quick form, today's own entries with
 * Cancel and Print. No report or salary sheet here; the Salary type shows only for a user with
 * the salary right (`permissions.salary`). Reached from the name menu and from POS › Day.
 */
export default function PosExpensesPage() {
  const router = useRouter();
  const session = usePosSession();
  const frame = usePosFrame();
  const [settings, setSettings] = useState<ExpenseSettings | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/pos/login");
      return;
    }
    let live = true;
    fetchExpenseSettings(posExpenseApi)
      .then((s) => {
        if (live) {
          setSettings(s);
          setError(null);
        }
      })
      .catch((err) => {
        if (!live) return;
        if (err instanceof ApiError && err.status === 401) {
          router.replace("/pos/login");
          return;
        }
        setError(expenseErrorText(err, "Could not open the expenses book"));
      });
    return () => {
      live = false;
    };
  }, [router, session.ready, session.token, attempt]);

  return (
    <div className="app-shell">
      <OfflineBanner />
      <PosTopBar subtitle={`Expenses${settings?.branch?.name ? ` · ${settings.branch.name}` : ""}`} />
      <main className="exp exp-pos-main">
        <h1>
          Expenses <small lang="ml">ചെലവ്</small>
        </h1>
        {error ? (
          <div className="error" role="alert" style={{ margin: "0.5rem 0" }}>
            {error}{" "}
            <button type="button" className="btn btn-ghost" style={{ minHeight: 44 }} onClick={() => setAttempt((n) => n + 1)}>
              Try again
            </button>
          </div>
        ) : null}
        {!settings && !error ? <p className="muted">Loading…</p> : null}
        {settings ? (
          <ExpenseBook
            client={posExpenseApi}
            settings={settings}
            create={createViaOutbox}
            shopName={frame?.shopName || session.slug || ""}
            givenBy={staffLabel(session.user)}
            ownOnly
          />
        ) : null}
      </main>
    </div>
  );
}
