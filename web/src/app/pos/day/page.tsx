"use client";

import "@/styles/day-close.css";

import Image from "next/image";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { FormEvent, useCallback, useEffect, useState } from "react";

import { DayReportView } from "@/components/dayclose/DayReportView";
import { OfflineBanner } from "@/components/pos/OfflineBanner";
import { CASH_REASONS } from "@/components/pos/ReasonSheet";
import { formatBusinessDate, formatDateTime } from "@/lib/datetime";
import {
  DENOMINATIONS,
  denominationTotal,
  money,
  type CashSession,
  type DayReport,
  type OpenBill,
  type ZReport,
} from "@/lib/dayClose";
import { OpenDrawerButton } from "@/components/pos/OpenDrawerButton";
import { isApprovalCancelled, withManagerApproval } from "@/lib/managerApproval";
import { api, ApiError } from "@/lib/pos/api";
import { brand } from "@/lib/pos/brand";
import { pageModuleOffMessage, usePosFeatures } from "@/lib/pos/usePosFeatures";
import { usePosSession } from "@/lib/pos/usePosSession";
import { isProvisionalNumber } from "@/lib/receipt";
import { staffLabel } from "@/lib/staffLabel";

type Step = "idle" | "count" | "done";

function errMsg(err: unknown, fallback: string): string {
  return err instanceof ApiError ? err.message : fallback;
}

export default function PosDayPage() {
  const router = useRouter();
  const session = usePosSession();
  const isManager = ["owner", "manager"].includes(session.user?.role || "");
  const shop = usePosFeatures(session.ready && !!session.token);

  const [loading, setLoading] = useState(true);
  const [current, setCurrent] = useState<CashSession | null>(null);
  const [businessToday, setBusinessToday] = useState("");
  const [branchName, setBranchName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [openFloat, setOpenFloat] = useState("");
  const [mvKind, setMvKind] = useState<"pay_in" | "pay_out">("pay_out");
  const [mvAmount, setMvAmount] = useState("");
  const [mvReason, setMvReason] = useState("");

  const [xReport, setXReport] = useState<DayReport | null>(null);

  const [step, setStep] = useState<Step>("idle");
  const [useDenoms, setUseDenoms] = useState(true);
  const [denoms, setDenoms] = useState<Record<string, number>>({});
  const [countedManual, setCountedManual] = useState("");
  const [closeNotes, setCloseNotes] = useState("");
  const [openBills, setOpenBills] = useState<OpenBill[]>([]);
  const [forceReason, setForceReason] = useState("");
  const [zReport, setZReport] = useState<ZReport | null>(null);

  const currency = current?.currency_code || "INR";

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api<CurrentTill>("/cashdesk/sessions/current/");
      setCurrent(res.session);
      setBusinessToday(res.business_date_today);
      setBranchName(res.branch?.name || "");
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/pos/login");
        return;
      }
      setError(errMsg(err, "Could not load the till session"));
    } finally {
      setLoading(false);
    }
  }, [router]);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/pos/login");
      return;
    }
    void load();
  }, [load, router, session.ready, session.token]);

  async function openDay(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const s = await api<CashSession>("/cashdesk/sessions/open/", {
        method: "POST",
        body: { opening_float: openFloat.trim() || "0" },
      });
      setCurrent(s);
      setOpenFloat("");
      setNote(`Day opened · business date ${formatBusinessDate(s.business_date)}`);
    } catch (err) {
      setError(errMsg(err, "Could not open the day"));
    } finally {
      setBusy(false);
    }
  }

  async function addMovement(e: FormEvent) {
    e.preventDefault();
    if (mvReason.trim().length < 3) {
      setError("Reason required (min 3 characters)");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await api("/cashdesk/sessions/current/movements/", {
        method: "POST",
        body: { kind: mvKind, amount: mvAmount.trim(), reason: mvReason.trim() },
      });
      setNote(`${mvKind === "pay_in" ? "Pay-in" : "Pay-out"} of ${money(mvAmount, currency)} recorded`);
      setMvAmount("");
      setMvReason("");
      await load();
    } catch (err) {
      setError(errMsg(err, "Could not record cash movement"));
    } finally {
      setBusy(false);
    }
  }

  async function loadX() {
    setBusy(true);
    setError(null);
    try {
      setXReport(await api<DayReport>("/cashdesk/sessions/current/x-report/"));
    } catch (err) {
      setError(errMsg(err, "Could not build X report"));
    } finally {
      setBusy(false);
    }
  }

  const counted = useDenoms ? denominationTotal(denoms) : Number(countedManual || 0);

  async function submitClose(force = false) {
    setBusy(true);
    setError(null);
    try {
      const body: Record<string, unknown> = {
        counted_cash: counted.toFixed(2),
        notes: closeNotes.trim(),
      };
      if (useDenoms) body.denominations = denoms;
      if (force) {
        body.force = true;
        body.force_reason = forceReason.trim();
      }
      // Blind count: variance over the limit opens the manager PIN pad (cash_variance).
      const z = await withManagerApproval(
        "cash_variance",
        (headers) => api<ZReport>("/cashdesk/sessions/current/close/", { method: "POST", body, headers }),
        {
          objectType: "CashSession",
          objectId: current?.id,
          description: "Cash count differs from expected by more than the allowed limit.",
        },
      );
      setZReport(z);
      setStep("done");
      setOpenBills([]);
      setCurrent(null);
      setXReport(null);
    } catch (err) {
      if (isApprovalCancelled(err)) return;
      if (err instanceof ApiError && err.code === "open_bills") {
        const details = err.details as { open_bills?: OpenBill[] } | null;
        setOpenBills(details?.open_bills || []);
        if (!details?.open_bills) await refreshOpenBills();
      }
      setError(errMsg(err, "Could not close the day"));
    } finally {
      setBusy(false);
    }
  }

  async function refreshOpenBills() {
    try {
      const x = await api<DayReport>("/cashdesk/sessions/current/x-report/");
      setOpenBills(x.open_bills);
    } catch {
      /* keep message */
    }
  }

  function startCount() {
    setStep("count");
    setDenoms({});
    setCountedManual("");
    setCloseNotes("");
    setOpenBills([]);
    setError(null);
    setNote(null);
    void refreshOpenBills();
  }

  if (!shop.has("billing.day_close")) {
    return (
      <div className="app-shell">
        <main className="main">
          <div className="error" role="alert">
            {pageModuleOffMessage("Day close")}
          </div>
          <Link className="btn btn-ghost" href="/pos/floor">
            Back to floor
          </Link>
        </main>
      </div>
    );
  }

  return (
    <div className="app-shell">
      <OfflineBanner />
      <header className="topbar">
        <div className="brand-lockup">
          <Image src={brand.logoSrc} alt="" width={36} height={36} />
          <div>
            <strong>{brand.name}</strong>
            <span>
              Day · {branchName || "…"} · {session.ready ? staffLabel(session.user) : "…"}
            </span>
          </div>
        </div>
        <Link className="btn btn-ghost" href="/pos/floor">
          Back to floor
        </Link>
      </header>

      <main className="main" style={{ display: "grid", gap: "1rem", alignContent: "start" }}>
        {error ? (
          <div className="error" role="alert">
            {error}
          </div>
        ) : null}
        {note ? (
          <div className="panel" role="status" style={{ background: "#dff3ec", color: "#2a6f5f" }}>
            {note}
          </div>
        ) : null}

        {loading ? <p className="muted">Loading till…</p> : null}

        {!loading && step === "done" && zReport ? (
          <section className="panel" style={{ maxWidth: 460 }}>
            <h1>Day closed · Z #{zReport.number}</h1>
            <p>
              Expected {money(zReport.summary.expected_cash, zReport.currency_code || currency)} · Counted{" "}
              {money(zReport.summary.counted_cash, zReport.currency_code || currency)}
            </p>
            <p
              className={`dc-variance ${Number(zReport.summary.variance) < 0 ? "is-short" : Number(zReport.summary.variance) > 0 ? "is-over" : ""}`}
            >
              Variance {Number(zReport.summary.variance) > 0 ? "+" : ""}
              {money(zReport.summary.variance, zReport.currency_code || currency)}
            </p>
            <div className="dc-print-root">
              <DayReportView report={{ ...zReport.snapshot, number: zReport.number }} />
            </div>
            <div style={{ display: "flex", gap: "0.5rem", marginTop: "0.75rem", flexWrap: "wrap" }}>
              <button type="button" className="btn btn-primary" onClick={() => window.print()} style={{ minHeight: 48 }}>
                Print Z report
              </button>
              <button
                type="button"
                className="btn btn-ghost"
                style={{ minHeight: 48 }}
                onClick={() => {
                  setStep("idle");
                  setZReport(null);
                  void load();
                }}
              >
                Done
              </button>
            </div>
          </section>
        ) : null}

        {!loading && step !== "done" && !current ? (
          <section className="panel" style={{ maxWidth: 420 }}>
            <h1>Open the day</h1>
            <p className="muted">
              Count the cash in the drawer before the first sale.
              {businessToday ? ` Business date: ${formatBusinessDate(businessToday)}.` : ""}
            </p>
            <form onSubmit={openDay}>
              <div className="field">
                <label htmlFor="open-float">Opening float</label>
                <input
                  id="open-float"
                  className="dc-big-input"
                  inputMode="decimal"
                  value={openFloat}
                  onChange={(e) => setOpenFloat(e.target.value.replace(/[^\d.]/g, ""))}
                  placeholder="0.00"
                  disabled={busy}
                />
              </div>
              <button type="submit" className="btn btn-primary" disabled={busy} style={{ minHeight: 48 }}>
                {busy ? "Opening…" : "Open day"}
              </button>
            </form>
          </section>
        ) : null}

        {!loading && current && step === "idle" ? (
          <div className="dc-pos-grid">
            <section className="panel">
              <h1>Till open</h1>
              <p>
                <strong>Business date {formatBusinessDate(current.business_date)}</strong>
                <br />
                <span className="muted">
                  Opened {formatDateTime(current.opened_at)} by {current.opened_by || "—"} · float{" "}
                  {money(current.opening_float, currency)}
                </span>
              </p>
              <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
                <button type="button" className="btn btn-secondary" disabled={busy} onClick={() => void loadX()} style={{ minHeight: 48 }}>
                  X report
                </button>
                <OpenDrawerButton className="btn btn-ghost" />
                <button type="button" className="btn btn-primary" disabled={busy} onClick={startCount} style={{ minHeight: 48 }}>
                  Close day…
                </button>
              </div>
            </section>

            <section className="panel">
              <h2>Pay-in / pay-out</h2>
              <form onSubmit={addMovement}>
                <div style={{ display: "flex", gap: "0.5rem", marginBottom: "0.5rem" }} role="group" aria-label="Type">
                  {(["pay_out", "pay_in"] as const).map((k) => (
                    <button
                      key={k}
                      type="button"
                      className={mvKind === k ? "btn btn-primary" : "btn btn-ghost"}
                      aria-pressed={mvKind === k}
                      onClick={() => setMvKind(k)}
                      style={{ minHeight: 48, flex: 1 }}
                    >
                      {k === "pay_out" ? "Pay out" : "Pay in"}
                    </button>
                  ))}
                </div>
                <div className="field">
                  <label htmlFor="mv-amount">Amount</label>
                  <input
                    id="mv-amount"
                    inputMode="decimal"
                    value={mvAmount}
                    onChange={(e) => setMvAmount(e.target.value.replace(/[^\d.]/g, ""))}
                    required
                    disabled={busy}
                  />
                </div>
                <div className="field">
                  <label htmlFor="mv-reason">Reason</label>
                  <input
                    id="mv-reason"
                    list="mv-reasons"
                    value={mvReason}
                    onChange={(e) => setMvReason(e.target.value)}
                    required
                    minLength={3}
                    disabled={busy}
                  />
                  <datalist id="mv-reasons">
                    {CASH_REASONS.map((r) => (
                      <option key={r} value={r} />
                    ))}
                  </datalist>
                </div>
                <button type="submit" className="btn btn-secondary" disabled={busy || !mvAmount} style={{ minHeight: 48 }}>
                  Record
                </button>
              </form>
              {current.movements.length ? (
                <ul style={{ marginTop: "0.75rem", paddingLeft: "1.1rem" }}>
                  {current.movements.map((mv) => (
                    <li key={mv.id}>
                      {mv.kind === "pay_in" ? "In" : "Out"} {money(mv.amount, currency)} · {mv.reason}
                      <span className="muted"> · {mv.created_by}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="muted" style={{ marginTop: "0.75rem" }}>
                  No petty cash yet.
                </p>
              )}
            </section>

            {xReport ? (
              <section className="panel">
                <h2>X report</h2>
                <p className="muted">Snapshot — the day stays open.</p>
                <div className="dc-print-root">
                  <DayReportView report={xReport} />
                </div>
                <button type="button" className="btn btn-ghost" onClick={() => window.print()} style={{ minHeight: 48, marginTop: "0.5rem" }}>
                  Print X report
                </button>
              </section>
            ) : null}
          </div>
        ) : null}

        {!loading && current && step === "count" ? (
          <section className="panel" style={{ maxWidth: 560 }}>
            <h1>Close day · count cash</h1>
            <p className="muted">
              Count the drawer and enter what is there. Expected cash is shown only after you submit.
            </p>
            {openBills.length ? (
              <div className="panel" role="alert" style={{ background: "#fdecea", color: "#8c1d18" }}>
                <strong>{openBills.length} bill(s) still open</strong> — settle or discard them first.
                <ul style={{ margin: "0.4rem 0 0", paddingLeft: "1.1rem" }}>
                  {openBills.map((b) => (
                    <li key={b.id}>
                      {isProvisionalNumber(b.number) ? "Open bill (no number yet)" : b.number} ·{" "}
                      {money(b.total, currency)} · {formatDateTime(b.created_at)}
                    </li>
                  ))}
                </ul>
                {isManager ? (
                  <div className="field" style={{ marginTop: "0.6rem" }}>
                    <label htmlFor="force-reason">Manager: force-close reason</label>
                    <input
                      id="force-reason"
                      value={forceReason}
                      onChange={(e) => setForceReason(e.target.value)}
                      placeholder="Why close with open bills?"
                    />
                    <button
                      type="button"
                      className="btn btn-danger"
                      style={{ minHeight: 48, marginTop: "0.5rem" }}
                      disabled={busy || forceReason.trim().length < 3}
                      onClick={() => void submitClose(true)}
                    >
                      Force close
                    </button>
                  </div>
                ) : (
                  <p style={{ margin: "0.4rem 0 0" }}>Only an owner or manager can close with open bills.</p>
                )}
              </div>
            ) : null}

            <div style={{ display: "flex", gap: "0.5rem", margin: "0.5rem 0" }} role="group" aria-label="Count mode">
              <button
                type="button"
                className={useDenoms ? "btn btn-primary" : "btn btn-ghost"}
                aria-pressed={useDenoms}
                onClick={() => setUseDenoms(true)}
                style={{ minHeight: 48 }}
              >
                Count notes
              </button>
              <button
                type="button"
                className={!useDenoms ? "btn btn-primary" : "btn btn-ghost"}
                aria-pressed={!useDenoms}
                onClick={() => setUseDenoms(false)}
                style={{ minHeight: 48 }}
              >
                Enter total
              </button>
            </div>

            {useDenoms ? (
              <div className="dc-denoms">
                {DENOMINATIONS.map((face) => (
                  <label key={face}>
                    <span>{money(face, currency).replace(/\.00$/, "")} ×</span>
                    <input
                      inputMode="numeric"
                      value={denoms[face] ? String(denoms[face]) : ""}
                      onChange={(e) => {
                        const n = Number(e.target.value.replace(/\D/g, "") || 0);
                        setDenoms((d) => ({ ...d, [face]: n }));
                      }}
                      aria-label={`Count of ${face}`}
                    />
                  </label>
                ))}
              </div>
            ) : (
              <div className="field">
                <label htmlFor="counted">Cash counted</label>
                <input
                  id="counted"
                  className="dc-big-input"
                  inputMode="decimal"
                  value={countedManual}
                  onChange={(e) => setCountedManual(e.target.value.replace(/[^\d.]/g, ""))}
                />
              </div>
            )}
            <p style={{ fontSize: "1.2rem", margin: "0.75rem 0" }}>
              Counted: <strong>{money(counted, currency)}</strong>
            </p>
            <div className="field">
              <label htmlFor="close-notes">Notes (optional)</label>
              <input id="close-notes" value={closeNotes} onChange={(e) => setCloseNotes(e.target.value)} />
            </div>
            <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
              <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => setStep("idle")} style={{ minHeight: 48 }}>
                Back
              </button>
              <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void submitClose(false)} style={{ minHeight: 48 }}>
                {busy ? "Closing…" : "Submit count & close day"}
              </button>
            </div>
          </section>
        ) : null}
      </main>
    </div>
  );
}

type CurrentTill = {
  session: CashSession | null;
  business_date_today: string;
  day_cutoff_hour: number;
  branch: { id: string; code: string; name: string };
};
