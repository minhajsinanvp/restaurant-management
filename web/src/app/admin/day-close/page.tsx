"use client";

import "@/styles/day-close.css";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { AdminShell } from "@/components/admin/AdminShell";
import { DayReportView } from "@/components/dayclose/DayReportView";
import { apiEnvelope, api, ApiError } from "@/lib/admin/api";
import { formatBusinessDate, formatDateTime } from "@/lib/datetime";
import { money, type ZReport, type ZReportSummary } from "@/lib/dayClose";
import { useAdminSession } from "@/lib/admin/useAdminSession";

const PAGE_SIZE = 30;

/** Owner/manager: Z report history + detail + 80mm reprint (docs/v2/types/day-close.md). */
export default function DayClosePage() {
  const router = useRouter();
  const session = useAdminSession();
  const [rows, setRows] = useState<ZReportSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [detail, setDetail] = useState<ZReport | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams({ page: String(page), page_size: String(PAGE_SIZE) });
      if (from) qs.set("from", from);
      if (to) qs.set("to", to);
      const res = await apiEnvelope<ZReportSummary[]>(`/cashdesk/z-reports/?${qs}`);
      setRows(res.data);
      setTotal(Number(res.meta.total || 0));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load Z reports");
    } finally {
      setLoading(false);
    }
  }, [page, from, to]);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/admin/login");
      return;
    }
    void load();
  }, [load, router, session.ready, session.token]);

  async function openDetail(id: string) {
    setError(null);
    try {
      setDetail(await api<ZReport>(`/cashdesk/z-reports/${id}/`));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load Z report");
    }
  }

  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <AdminShell>
      <section className="panel admin-settings-section">
        <h2>Day close</h2>
        <p className="muted">
          Z reports are final and never change. Cashiers open and close the day from POS → Day.
        </p>
        <div style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap", alignItems: "flex-end" }}>
          <div className="field" style={{ marginBottom: 0 }}>
            <label htmlFor="z-from">Business date from</label>
            <input id="z-from" type="date" value={from} onChange={(e) => { setPage(1); setFrom(e.target.value); }} />
          </div>
          <div className="field" style={{ marginBottom: 0 }}>
            <label htmlFor="z-to">To</label>
            <input id="z-to" type="date" value={to} onChange={(e) => { setPage(1); setTo(e.target.value); }} />
          </div>
        </div>
        {error ? <div className="error" role="alert" style={{ marginTop: "0.75rem" }}>{error}</div> : null}
      </section>

      <div className="dc-pos-grid">
        <section className="panel">
          {loading ? (
            <p className="muted">Loading…</p>
          ) : rows.length === 0 ? (
            <AdminEmptyState
              icon="calendar"
              title="No Z reports yet"
              description="When a till session is closed on POS, its Z report appears here."
            />
          ) : (
            <div style={{ overflowX: "auto" }}>
              <table className="table" style={{ width: "100%" }}>
                <thead>
                  <tr>
                    <th scope="col">Z #</th>
                    <th scope="col">Business date</th>
                    <th scope="col">Branch</th>
                    <th scope="col">Net sales</th>
                    <th scope="col">Variance</th>
                    <th scope="col">Closed by</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => (
                    <tr key={r.id}>
                      <td>
                        <button type="button" className="btn btn-ghost" onClick={() => void openDetail(r.id)} style={{ minHeight: 40 }}>
                          #{r.number}
                        </button>
                      </td>
                      <td>{formatBusinessDate(r.business_date)}</td>
                      <td>{r.branch.name}</td>
                      <td>{money(r.summary.net_sales, r.currency_code)} · {r.summary.bills} bills</td>
                      <td style={{ color: Number(r.summary.variance) !== 0 ? "#b3261e" : undefined }}>
                        {Number(r.summary.variance) > 0 ? "+" : ""}
                        {money(r.summary.variance, r.currency_code)}
                        {r.summary.force_closed ? " · forced" : ""}
                      </td>
                      <td>
                        {r.summary.closed_by}
                        <div className="muted" style={{ fontSize: "0.85rem" }}>{formatDateTime(r.created_at)}</div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {pages > 1 ? (
            <div style={{ display: "flex", gap: "0.5rem", marginTop: "0.75rem", alignItems: "center" }}>
              <button type="button" className="btn btn-ghost" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>Previous</button>
              <span className="muted">Page {page} of {pages}</span>
              <button type="button" className="btn btn-ghost" disabled={page >= pages} onClick={() => setPage((p) => p + 1)}>Next</button>
            </div>
          ) : null}
        </section>

        {detail ? (
          <section className="panel">
            <div style={{ display: "flex", justifyContent: "space-between", gap: "0.5rem", flexWrap: "wrap" }}>
              <h3 style={{ margin: 0 }}>Z #{detail.number} · {formatBusinessDate(detail.business_date)}</h3>
              <div style={{ display: "flex", gap: "0.5rem" }}>
                <button type="button" className="btn btn-primary" onClick={() => window.print()}>Print (80mm)</button>
                <button type="button" className="btn btn-ghost" onClick={() => setDetail(null)}>Close</button>
              </div>
            </div>
            <div className="dc-print-root" style={{ marginTop: "0.75rem" }}>
              <DayReportView report={{ ...detail.snapshot, number: detail.number }} duplicate />
            </div>
          </section>
        ) : null}
      </div>
    </AdminShell>
  );
}
