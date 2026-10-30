"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { DateRangePicker } from "@/components/DateRangePicker";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { apiEnvelope, api, ApiError } from "@/lib/admin/api";
import { auditActionParam, auditFiltersFromSearch, VOIDS_GROUP } from "@/lib/admin/auditFilters";
import { formatDateTime } from "@/lib/datetime";
import { useAdminSession } from "@/lib/admin/useAdminSession";

type UserRef = { id: string; name: string; role: string } | null;

type AuditRow = {
  id: string;
  created_at: string;
  action: string;
  actor: UserRef;
  approver: UserRef;
  object_type: string;
  object_id: string;
  request_id: string;
  payload: Record<string, unknown>;
};

type StaffUser = { id: string; username: string; role: string };

const PAGE_SIZE = 50;

const SUMMARY_KEYS: [string, string][] = [
  ["name", "Item"],
  ["number", "Bill / order"],
  ["invoice_number", "Bill"],
  ["credit_note", "Credit note"],
  ["login_name", "Staff"],
  ["reason", "Reason"],
  ["reason_code", "Reason"],
  ["approved_action", "Approved"],
  ["amount", "Amount"],
  ["total", "Total"],
  ["method", "Method"],
  ["refund_method", "Refund by"],
  ["business_date", "Business date"],
  ["opening_float", "Float"],
  ["variance", "Variance"],
  ["qty_delta", "Qty change"],
  ["qty", "Qty"],
  ["quantity", "Qty"],
  ["voided_quantity", "Qty off"],
];

const CODE_KEYS = new Set(["reason_code", "approved_action", "method", "refund_method"]);
/** Item counts: "1.000" → "1". */
const QTY_KEYS = new Set(["quantity", "voided_quantity"]);

/** Human value: open bills carry a provisional OPEN-… reference — never show it; codes lose "_". */
function showValue(key: string, v: unknown): string {
  const text = String(v);
  if ((key === "number" || key === "invoice_number") && text.startsWith("OPEN-")) return "open bill";
  if (QTY_KEYS.has(key) && Number.isFinite(Number(text))) return String(Number(text));
  return CODE_KEYS.has(key) ? text.replace(/_/g, " ") : text;
}

/** Short human summary of an audit payload (reason, amounts, before → after). */
function summarize(row: AuditRow): string {
  const p = row.payload || {};
  const parts: string[] = [];
  for (const [key, label] of SUMMARY_KEYS) {
    const v = p[key];
    if (v !== undefined && v !== null && v !== "") parts.push(`${label}: ${showValue(key, v)}`);
  }
  // Items in a void / cancel / removal: "2× Tea, 1× Puff" (quantity_removed on a bill removal).
  if (Array.isArray(p.lines) && p.lines.length && typeof p.lines[0] === "object") {
    const items = (p.lines as Record<string, unknown>[])
      .map((l) => `${Number(l.quantity_removed ?? l.quantity) || ""}× ${String(l.name ?? "")}`)
      .join(", ");
    parts.push(`Items: ${items}`);
  }
  const before = p.before as Record<string, string> | undefined;
  const after = p.after as Record<string, string> | undefined;
  const changed = Array.isArray(p.changed) ? (p.changed as string[]) : after ? Object.keys(after) : [];
  if (before && after) {
    for (const k of changed) parts.push(`${k.replace(/_/g, " ")}: ${before[k] || "—"} → ${after[k] || "—"}`);
  }
  return parts.join(" · ");
}

/** "invoice.refund" → "Invoice · refund" (the raw code stays in the tooltip). */
function actionLabel(action: string): string {
  const [head, ...rest] = action.split(".");
  const h = head.replace(/_/g, " ");
  const t = rest.join(" ").replace(/_/g, " ");
  return `${h.charAt(0).toUpperCase()}${h.slice(1)}${t ? ` · ${t}` : ""}`;
}

export default function AuditLogPage() {
  const router = useRouter();
  const session = useAdminSession();
  const [rows, setRows] = useState<AuditRow[]>([]);
  const [actions, setActions] = useState<string[]>([]);
  const [staff, setStaff] = useState<StaffUser[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [action, setAction] = useState("");
  const [actor, setActor] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  // Filters can come in the link (dashboard "Voids today"): read once before the first load.
  const [linkRead, setLinkRead] = useState(false);

  useEffect(() => {
    const f = auditFiltersFromSearch(window.location.search);
    setFrom(f.from);
    setTo(f.to);
    setAction(f.action);
    setActor(f.actor);
    setLinkRead(true);
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams({ page: String(page), page_size: String(PAGE_SIZE) });
      if (from) qs.set("from", from);
      if (to) qs.set("to", to);
      const actionParam = auditActionParam(action);
      if (actionParam) qs.set(...actionParam);
      if (actor) qs.set("actor", actor);
      const res = await apiEnvelope<AuditRow[]>(`/audit/logs/?${qs}`);
      setRows(res.data);
      setTotal(Number(res.meta.total || 0));
      if (Array.isArray(res.meta.actions)) setActions(res.meta.actions as string[]);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load audit log");
    } finally {
      setLoading(false);
    }
  }, [page, from, to, action, actor]);

  useEffect(() => {
    if (!session.ready || !linkRead) return;
    if (!session.token) {
      router.replace("/admin/login");
      return;
    }
    void load();
  }, [linkRead, load, router, session.ready, session.token]);

  useEffect(() => {
    if (!session.ready || !session.token) return;
    api<StaffUser[]>("/staff/").then(setStaff).catch(() => setStaff([]));
  }, [session.ready, session.token]);

  const families = Array.from(new Set(actions.map((a) => a.split(".")[0])));
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <>
      <section className="panel admin-settings-section">
        <h2>Audit log</h2>
        <p className="muted">
          Who changed money, stock, staff and settings — with the approving manager. Records cannot be edited.
        </p>
        <div style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap", alignItems: "flex-end" }}>
          <div className="field" style={{ marginBottom: 0 }}>
            <span className="field-label" id="a-dates">
              Dates
            </span>
            <DateRangePicker
              value={{ from, to }}
              labelledBy="a-dates"
              onChange={(r) => {
                setPage(1);
                setFrom(r.from);
                setTo(r.to);
              }}
            />
          </div>
          <div className="field" style={{ marginBottom: 0 }}>
            <label htmlFor="a-action">Action</label>
            <select id="a-action" value={action} onChange={(e) => { setPage(1); setAction(e.target.value); }}>
              <option value="">All actions</option>
              <option value={VOIDS_GROUP}>Voids (every kind)</option>
              {families.map((f) => (
                <optgroup key={f} label={f}>
                  <option value={f}>All {f}</option>
                  {actions.filter((a) => a.startsWith(`${f}.`)).map((a) => (
                    <option key={a} value={a}>{a}</option>
                  ))}
                </optgroup>
              ))}
            </select>
          </div>
          <div className="field" style={{ marginBottom: 0 }}>
            <label htmlFor="a-actor">Staff</label>
            <select id="a-actor" value={actor} onChange={(e) => { setPage(1); setActor(e.target.value); }}>
              <option value="">Everyone</option>
              {staff.map((u) => (
                <option key={u.id} value={u.id}>{u.username} ({u.role})</option>
              ))}
            </select>
          </div>
        </div>
        {error ? <div className="error" role="alert" style={{ marginTop: "0.75rem" }}>{error}</div> : null}
      </section>

      <section className="panel">
        {loading ? (
          <p className="muted">Loading…</p>
        ) : rows.length === 0 ? (
          <AdminEmptyState icon="lock" title="No audit entries" description="Nothing matches these filters." />
        ) : (
          <div style={{ overflowX: "auto" }}>
            <table className="table" style={{ width: "100%" }}>
              <thead>
                <tr>
                  <th scope="col">When</th>
                  <th scope="col">Action</th>
                  <th scope="col">By</th>
                  <th scope="col">Approved by</th>
                  <th scope="col">Details</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.id}>
                    <td style={{ minWidth: "7.5rem" }}>{formatDateTime(r.created_at)}</td>
                    <td title={r.action}>{actionLabel(r.action)}</td>
                    <td>{r.actor ? `${r.actor.name} (${r.actor.role})` : "—"}</td>
                    <td>{r.approver && r.approver.id !== r.actor?.id ? r.approver.name : r.approver ? "self" : "—"}</td>
                    <td style={{ minWidth: "16rem" }}>
                      <div>{summarize(r) || r.object_type || "—"}</div>
                      <button
                        type="button"
                        className="btn btn-ghost"
                        style={{ minHeight: 36, padding: "0 0.6rem", fontSize: "0.85rem" }}
                        aria-expanded={open === r.id}
                        onClick={() => setOpen(open === r.id ? null : r.id)}
                      >
                        {open === r.id ? "Hide raw" : "Raw"}
                      </button>
                      {open === r.id ? (
                        <pre style={{ whiteSpace: "pre-wrap", fontSize: "0.8rem", margin: "0.3rem 0 0" }}>
                          {JSON.stringify({ object: `${r.object_type}:${r.object_id}`, request_id: r.request_id, ...r.payload }, null, 2)}
                        </pre>
                      ) : null}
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
            <span className="muted">Page {page} of {pages} · {total} entries</span>
            <button type="button" className="btn btn-ghost" disabled={page >= pages} onClick={() => setPage((p) => p + 1)}>Next</button>
          </div>
        ) : null}
      </section>
    </>
  );
}
