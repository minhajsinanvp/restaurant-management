"use client";

import "@/styles/activity.css";

import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";

import { DateRangePicker } from "@/components/DateRangePicker";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { AuditPager, AuditRow } from "@/components/admin/AuditRow";
import { apiEnvelope, api, ApiError } from "@/lib/admin/api";
import {
  actionWords,
  auditFiltersFromSearch,
  auditKindParams,
  VOIDS_KIND,
  type AuditKindFilter,
} from "@/lib/admin/auditFilters";
import {
  AUDIT_KINDS,
  auditCounts,
  isAuditTabKind,
  isSingleDay,
  kindLabel,
  type AuditCounts,
  type AuditPlainRow,
  type ShopAuditRow,
} from "@/lib/admin/auditRows";
import { useAdminSession } from "@/lib/admin/useAdminSession";
import { tenantCurrency } from "@/lib/tenantLocale";

type StaffUser = { id: string; username: string; role: string };

const PAGE_SIZE = 50;
/** Kind menu value for an old `?action=` link (that one action, until another kind is picked). */
const OLD_ACTION = "__action";

export default function AuditLogPage() {
  const router = useRouter();
  const session = useAdminSession();
  const [rows, setRows] = useState<ShopAuditRow[]>([]);
  const [counts, setCounts] = useState<AuditCounts>({});
  const [staff, setStaff] = useState<StaffUser[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [kind, setKind] = useState<AuditKindFilter>("");
  const [action, setAction] = useState("");
  const [actor, setActor] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [openId, setOpenId] = useState<string | null>(null);
  // Filters can come in the link (dashboard "Voids today"): read once before the first load.
  const [linkRead, setLinkRead] = useState(false);
  const seq = useRef(0);

  useEffect(() => {
    const f = auditFiltersFromSearch(window.location.search);
    setFrom(f.from);
    setTo(f.to);
    setKind(f.kind);
    setAction(f.action);
    setActor(f.actor);
    setLinkRead(true);
  }, []);

  const load = useCallback(async () => {
    const id = ++seq.current;
    setLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams({ page: String(page), page_size: String(PAGE_SIZE) });
      if (from) qs.set("from", from);
      if (to) qs.set("to", to);
      for (const [k, v] of auditKindParams({ kind, action })) qs.set(k, v);
      if (actor) qs.set("actor", actor);
      const res = await apiEnvelope<ShopAuditRow[]>(`/audit/logs/?${qs}`);
      if (id !== seq.current) return;
      setRows(Array.isArray(res.data) ? res.data : []);
      setTotal(Number(res.meta.total || 0));
      setCounts(auditCounts(res.meta.counts));
    } catch (err) {
      if (id !== seq.current) return;
      setError(err instanceof ApiError ? err.message : "Something went wrong. Try again.");
    } finally {
      if (id === seq.current) setLoading(false);
    }
  }, [page, from, to, kind, action, actor]);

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

  function resetPage() {
    setPage(1);
    setOpenId(null);
  }

  function pickKind(value: string) {
    if (value === OLD_ACTION) return;
    resetPage();
    setAction("");
    setKind(value === VOIDS_KIND || isAuditTabKind(value) ? value : "");
  }

  function whoActivity(row: AuditPlainRow) {
    if (!row.actor) return;
    resetPage();
    setActor(row.actor.id);
  }

  const currency = tenantCurrency();
  const showDay = !isSingleDay(from, to);
  const countText = (n: number | undefined) => (typeof n === "number" ? ` (${n})` : "");
  const kindValue = action && !kind ? OLD_ACTION : kind;
  const staffIds = new Set(staff.map((u) => u.id));

  return (
    <>
      <section className="panel admin-settings-section">
        <h2>Audit log</h2>
        <p className="muted">
          Who did what, in plain words: money, stock, staff, settings and sign-ins, with the
          approving manager. Records cannot be edited.
        </p>
        <div className="act-shop-filters">
          <div className="field">
            <span className="field-label" id="a-dates">
              Dates
            </span>
            <DateRangePicker
              value={{ from, to }}
              labelledBy="a-dates"
              onChange={(r) => {
                resetPage();
                setFrom(r.from);
                setTo(r.to);
              }}
            />
          </div>
          <div className="field">
            <label htmlFor="a-kind">Kind</label>
            <select id="a-kind" value={kindValue} onChange={(e) => pickKind(e.target.value)}>
              {action && !kind ? <option value={OLD_ACTION}>Only: {actionWords(action)}</option> : null}
              <option value="">All{countText(counts.all)}</option>
              <option value={VOIDS_KIND}>Voids (every kind)</option>
              {AUDIT_KINDS.map((k) => (
                <option key={k} value={k}>
                  {kindLabel(k)}
                  {countText(counts[k])}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="a-actor">Staff</label>
            <select
              id="a-actor"
              value={actor}
              onChange={(e) => {
                resetPage();
                setActor(e.target.value);
              }}
            >
              <option value="">Everyone</option>
              {staff.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.username} ({u.role})
                </option>
              ))}
            </select>
          </div>
        </div>
      </section>

      <section className="panel" aria-label="Audit entries">
        <div className="act-box" aria-busy={loading}>
          {error ? (
            <div className="act-error" role="alert">
              <p>
                <strong>Could not load the audit log.</strong> {error}
              </p>
              <button type="button" className="btn btn-ghost" onClick={() => void load()}>
                Try again
              </button>
            </div>
          ) : loading ? (
            <div className="act-skeleton" role="status">
              <span className="act-sr">Loading audit log…</span>
              {Array.from({ length: 6 }, (_, i) => (
                <span key={i} className="act-skeleton-row" aria-hidden="true" />
              ))}
            </div>
          ) : rows.length === 0 ? (
            <AdminEmptyState
              icon="lock"
              title="No audit entries"
              description={
                kind === "orders"
                  ? "No orders or KOTs match these filters."
                  : "Nothing matches these filters. Orders and KOTs show under Kind → Orders & KOT."
              }
            />
          ) : (
            <ul className="act-rows">
              {rows.map((r) => (
                <AuditRow
                  key={r.id}
                  row={r}
                  currency={currency}
                  showDay={showDay}
                  open={openId === r.id}
                  onToggle={(id) => setOpenId((cur) => (cur === id ? null : id))}
                  onWhoActivity={r.actor && staffIds.has(r.actor.id) ? whoActivity : undefined}
                />
              ))}
            </ul>
          )}
        </div>
        {!error ? (
          <AuditPager
            page={page}
            pageSize={PAGE_SIZE}
            total={total}
            disabled={loading}
            onPage={(p) => {
              setPage(p);
              setOpenId(null);
            }}
          />
        ) : null}
      </section>
    </>
  );
}
