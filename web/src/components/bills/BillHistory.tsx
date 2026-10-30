"use client";

import "@/styles/bills.css";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useId, useRef, useState } from "react";

import { DateRangePicker } from "@/components/DateRangePicker";
import { ApiError } from "@/lib/apiCore";
import {
  billLabel,
  getBill,
  getInvoiceCredit,
  formatAmount,
  listBills,
  listBillsWithTotals,
  markJustReprinted,
  reprintBill,
  type ApiFn,
  type ApiMetaFn,
  type Bill,
  type BillMethod,
  type BillStatus,
  type BillTotals,
  type InvoiceCredit,
} from "@/lib/bills";
import { formatDateTime } from "@/lib/datetime";
import { lineModifierNames } from "@/lib/lineModifiers";
import { isApprovalCancelled, withManagerApproval } from "@/lib/managerApproval";
import { lineDiscountOf, lineGross, lineNet, receiptDiscountLabel } from "@/lib/pos/lineDiscounts";
import { hasPacking, invoicePacking } from "@/lib/pos/packing";
import { anyHasTakenBy, NOT_RECORDED_LABEL, staffRefName, waiterLabel } from "@/lib/staffRef";

import { RefundSheet } from "./RefundSheet";

const PAGE = 30;
/** Search as you type waits this long after the last key (billing.md § Bill history "UI"). */
const SEARCH_DEBOUNCE_MS = 300;

const STATUS_LABEL: Record<BillStatus, string> = { open: "Open", closed: "Closed", void: "Void" };

const METHOD_CHIPS: { value: BillMethod | ""; label: string }[] = [
  { value: "", label: "Any" },
  { value: "cash", label: "Cash" },
  { value: "upi", label: "UPI" },
  { value: "card", label: "Card" },
];

const STATUS_CHIPS: { value: BillStatus | ""; label: string }[] = [
  { value: "", label: "All" },
  { value: "closed", label: "Closed" },
  { value: "open", label: "Open" },
  { value: "void", label: "Void" },
];

function errText(err: unknown, fallback: string): string {
  return err instanceof Error ? err.message : fallback;
}

/** `GET /staff/` row (staff.md); only owner / manager may call it, so Admin only. */
type StaffOption = { id: string; username: string; role: string; is_active: boolean };

/** Waiter filter options: everyone who can take an order (kitchen accounts never do). */
function waiterOptions(staff: readonly StaffOption[]): StaffOption[] {
  return staff.filter((u) => u.role !== "kitchen" && u.username);
}

/**
 * Bill history with receipt, reprint (DUPLICATE) and refund / credit note.
 * `surface` decides links: POS opens `/pos/receipt/<id>` and `/pos/credit-note/<id>`,
 * Admin opens `/admin/bills/credit-note/<id>`.
 */
export function BillHistory({
  api,
  apiMeta,
  surface,
  initialBillId,
}: {
  api: ApiFn;
  /** Same API returning `meta` too: the first page then carries the totals bar. */
  apiMeta?: ApiMetaFn;
  surface: "pos" | "admin";
  /** Open this bill once on mount (Admin `?bill=<id>`, from Orders → All orders). */
  initialBillId?: string;
}) {
  const router = useRouter();
  const [q, setQ] = useState("");
  const [status, setStatus] = useState<BillStatus | "">("closed");
  const datesLabelId = useId();
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [method, setMethod] = useState<BillMethod | "">("");
  const [totals, setTotals] = useState<BillTotals | null>(null);
  const [bills, setBills] = useState<Bill[]>([]);
  const [hasMore, setHasMore] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [offline, setOffline] = useState(false);
  /** Admin Waiter filter (staff-sales.md): "" all, a staff id, or "none" (not recorded). */
  const [takenBy, setTakenBy] = useState("");
  const [staff, setStaff] = useState<StaffOption[] | null>(null);
  /** Set once any loaded bill carries `taken_by`: an older API ignores the filter, so hide it. */
  const [recordsWaiter, setRecordsWaiter] = useState(false);

  const [selected, setSelected] = useState<Bill | null>(null);
  const [credit, setCredit] = useState<InvoiceCredit | null>(null);
  const [detailBusy, setDetailBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [refundOpen, setRefundOpen] = useState(false);
  const reqId = useRef(0);
  const detailRef = useRef<HTMLElement>(null);

  // Phones stack the detail under the list — bring it into view when a bill opens.
  useEffect(() => {
    if (!selected?.id || !detailRef.current) return;
    const el = detailRef.current;
    const r = el.getBoundingClientRect();
    if (r.top < 0 || r.top > window.innerHeight - 80) {
      el.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }, [selected?.id]);

  const creditNoteHref = useCallback(
    (id: string) =>
      surface === "pos" ? `/pos/credit-note/${id}` : `/admin/bills/credit-note/${id}`,
    [surface],
  );

  const load = useCallback(
    async (offset = 0) => {
      const my = ++reqId.current;
      setLoading(true);
      setError(null);
      try {
        const filters = { q, status, from, to, taken_by: takenBy, method, limit: PAGE, offset };
        let rows: Bill[];
        if (offset === 0 && apiMeta) {
          const res = await listBillsWithTotals(apiMeta, filters);
          if (my !== reqId.current) return;
          rows = res.rows;
          setTotals(res.totals);
        } else {
          rows = await listBills(api, filters);
        }
        if (my !== reqId.current) return;
        if (anyHasTakenBy(rows)) setRecordsWaiter(true);
        setBills((prev) => (offset === 0 ? rows : [...prev, ...rows]));
        setHasMore(rows.length === PAGE);
        setOffline(false);
      } catch (err) {
        if (my !== reqId.current) return;
        if (err instanceof ApiError && err.status === 0) setOffline(true);
        setError(errText(err, "Could not load bills"));
      } finally {
        if (my === reqId.current) setLoading(false);
      }
    },
    [api, apiMeta, q, status, from, to, takenBy, method],
  );

  // Status / date / waiter changes reload immediately.
  useEffect(() => {
    void load(0);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [status, from, to, takenBy, method]);

  // Search as you type: 300 ms after the last key (Enter / Search still search at once).
  const searched = useRef(q);
  useEffect(() => {
    if (searched.current === q) return; // mount (the effect above loads)
    searched.current = q;
    const t = window.setTimeout(() => void load(0), SEARCH_DEBOUNCE_MS);
    return () => window.clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q]);

  // Admin only: the staff list for the Waiter filter. On failure the filter stays hidden.
  useEffect(() => {
    if (surface !== "admin") return;
    let cancelled = false;
    api<StaffOption[]>("/staff/")
      .then((rows) => {
        if (!cancelled) setStaff(waiterOptions(rows));
      })
      .catch(() => {
        if (!cancelled) setStaff(null);
      });
    return () => {
      cancelled = true;
    };
  }, [api, surface]);

  const showWaiterFilter = surface === "admin" && staff !== null && recordsWaiter;

  const openBill = useCallback(
    async (id: string) => {
      setDetailBusy(true);
      setNote(null);
      setError(null);
      try {
        const bill = await getBill(api, id);
        setSelected(bill);
        setCredit(bill.status === "closed" ? await getInvoiceCredit(api, id) : null);
      } catch (err) {
        setError(errText(err, "Could not open bill"));
      } finally {
        setDetailBusy(false);
      }
    },
    [api],
  );

  // A deep link (`?bill=<id>`) opens that bill once, whatever the list's filters show.
  const openedInitial = useRef<string | null>(null);
  useEffect(() => {
    if (!initialBillId || openedInitial.current === initialBillId) return;
    openedInitial.current = initialBillId;
    void openBill(initialBillId);
  }, [initialBillId, openBill]);

  async function reprint() {
    if (!selected) return;
    setDetailBusy(true);
    setNote(null);
    setError(null);
    try {
      const id = selected.id;
      await withManagerApproval("reprint", (headers) => reprintBill(api, id, headers), {
        objectType: "Invoice",
        objectId: id,
        description: `Reprint ${selected.number} (prints as DUPLICATE)`,
      });
      setNote("Reprint sent — the copy is marked DUPLICATE.");
      // Same tab: a window.open after the PIN pad is not a user gesture (popup blockers).
      if (surface === "pos") {
        markJustReprinted(id);
        router.push(`/pos/receipt/${id}`);
      }
    } catch (err) {
      if (!isApprovalCancelled(err)) setError(errText(err, "Reprint failed"));
    } finally {
      setDetailBusy(false);
    }
  }

  const remaining = Number(credit?.remaining_total ?? 0);
  const cur = selected?.currency_code || "INR";

  const detail = (() => {
    if (!selected) return null;
    return (
      <section ref={detailRef} className="bh-detail" aria-label={`Bill ${billLabel(selected)}`}>
        <header className="bh-detail-head">
          <div>
            <h2>{billLabel(selected)}</h2>
            <p className="bh-muted">
              {formatDateTime(selected.closed_at || selected.created_at)} ·{" "}
              <span className={`bh-status bh-status--${selected.status}`}>{STATUS_LABEL[selected.status]}</span>
              {selected.buyer_name ? ` · ${selected.buyer_name}` : ""}
              {selected.is_no_charge ? " · Complimentary (no charge)" : ""}
              {waiterLabel(selected.taken_by) ? ` · ${waiterLabel(selected.taken_by)}` : ""}
            </p>
          </div>
          <button
            type="button"
            className="bh-btn bh-btn--ghost"
            onClick={() => {
              setSelected(null);
              setCredit(null);
              setRefundOpen(false);
            }}
          >
            Close
          </button>
        </header>

        <table className="bh-lines">
          <thead>
            <tr>
              <th scope="col">Item</th>
              <th scope="col">Qty</th>
              <th scope="col">Amount</th>
            </tr>
          </thead>
          <tbody>
            {selected.lines.map((ln) => {
              const adj = lineDiscountOf(ln);
              return (
                <tr key={ln.id}>
                  <td>
                    {ln.name_snapshot}
                    {lineModifierNames(ln.modifiers).map((m, mi) => (
                      <div key={`${m}-${mi}`} className="bh-mod">
                        + {m}
                      </div>
                    ))}
                    {adj.type !== "none" ? (
                      <div className={`bh-adj${adj.type === "nc" ? " is-nc" : ""}`}>
                        {receiptDiscountLabel(adj)} −{formatAmount(adj.amount, cur)}
                      </div>
                    ) : null}
                  </td>
                  <td>{Number(ln.quantity)}</td>
                  <td>
                    {adj.type !== "none" ? (
                      <>
                        <s className="bh-gross">
                          <span className="bh-sr">was </span>
                          {formatAmount(lineGross(ln), cur)}
                        </s>{" "}
                        <span className="bh-sr">now </span>
                        {formatAmount(lineNet(ln), cur)}
                      </>
                    ) : (
                      formatAmount(lineGross(ln), cur)
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {/* Same rows as the printed bill, so the figures add up to the total. */}
        <dl className="bh-totals">
          <div>
            <dt>Sub total</dt>
            <dd>{formatAmount(selected.subtotal, cur)}</dd>
          </div>
          {Number(selected.line_discount_amount || 0) > 0 ? (
            <div>
              <dt>Item discounts</dt>
              <dd>−{formatAmount(selected.line_discount_amount, cur)}</dd>
            </div>
          ) : null}
          {Number(selected.no_charge_amount || 0) > 0 ? (
            <div>
              <dt>Complimentary</dt>
              <dd>−{formatAmount(selected.no_charge_amount, cur)}</dd>
            </div>
          ) : null}
          {Number(selected.discount_amount || 0) > 0 ? (
            <div>
              <dt>Discount{selected.discount_reason ? ` · ${selected.discount_reason}` : ""}</dt>
              <dd>−{formatAmount(selected.discount_amount, cur)}</dd>
            </div>
          ) : null}
          {Number(selected.service_charge_amount || 0) > 0 ? (
            <div>
              <dt>{selected.service_charge_label || "Service charge"}</dt>
              <dd>{formatAmount(selected.service_charge_amount, cur)}</dd>
            </div>
          ) : null}
          {hasPacking(invoicePacking(selected)) ? (
            <div>
              <dt>Packing charge</dt>
              <dd>{formatAmount(invoicePacking(selected), cur)}</dd>
            </div>
          ) : null}
          <div>
            <dt>GST</dt>
            <dd>{formatAmount(selected.tax_amount, cur)}</dd>
          </div>
          {Number(selected.round_off || 0) !== 0 ? (
            <div>
              <dt>Round off</dt>
              <dd>
                {Number(selected.round_off) > 0 ? "+" : "−"}
                {formatAmount(Math.abs(Number(selected.round_off)), cur)}
              </dd>
            </div>
          ) : null}
          <div className="bh-grand">
            <dt>Total</dt>
            <dd>{formatAmount(selected.total, cur)}</dd>
          </div>
          {selected.payments.map((p) => (
            <div key={p.id}>
              <dt>
                Paid · {p.method.toUpperCase()}
                {staffRefName(p.received_by) ? ` · by ${staffRefName(p.received_by)}` : ""}
              </dt>
              <dd>{formatAmount(p.amount, cur)}</dd>
            </div>
          ))}
        </dl>

        {credit && credit.credit_notes.length > 0 ? (
          <div className="bh-credits">
            <h3>Credit notes</h3>
            <ul>
              {credit.credit_notes.map((cn) => (
                <li key={cn.id}>
                  <Link href={creditNoteHref(cn.id)}>{cn.number}</Link>
                  <span>
                    −{formatAmount(cn.total, cn.currency_code)} · {cn.refund_method}
                  </span>
                </li>
              ))}
            </ul>
            <p className="bh-muted">
              Left to credit: {formatAmount(credit.remaining_total, cur)}
            </p>
          </div>
        ) : null}

        <div className="bh-actions">
          {surface === "pos" && selected.status !== "void" ? (
            <Link className="bh-btn" href={`/pos/receipt/${selected.id}`}>
              View receipt
            </Link>
          ) : null}
          {selected.status === "closed" ? (
            <>
              <button
                type="button"
                className="bh-btn"
                disabled={detailBusy}
                onClick={() => void reprint()}
              >
                Reprint
              </button>
              <button
                type="button"
                className="bh-btn bh-btn--danger"
                disabled={detailBusy || remaining <= 0}
                onClick={() => setRefundOpen(true)}
                title={
                  remaining > 0
                    ? undefined
                    : selected.is_no_charge
                      ? "Complimentary bill: nothing to refund"
                      : "Already fully credited"
                }
              >
                Refund / credit note
              </button>
            </>
          ) : null}
        </div>
      </section>
    );
  })();

  return (
    <div className={`bh bh--${surface}`}>
      <form
        className="bh-filters"
        role="search"
        onSubmit={(e) => {
          e.preventDefault();
          void load(0);
        }}
      >
        <label className="bh-field bh-field--grow">
          <span>Search</span>
          <input
            type="search"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Bill number, customer name or phone"
          />
        </label>
        <div className="bh-field">
          <span id={datesLabelId}>Dates</span>
          <DateRangePicker
            value={{ from, to }}
            labelledBy={datesLabelId}
            onChange={(r) => {
              setFrom(r.from);
              setTo(r.to);
            }}
          />
        </div>
        {showWaiterFilter && staff ? (
          <label className="bh-field">
            <span>Waiter</span>
            <select value={takenBy} onChange={(e) => setTakenBy(e.target.value)}>
              <option value="">All</option>
              {staff.map((u) => (
                <option key={u.id} value={u.id}>
                  {`${u.username}${u.is_active === false ? " (inactive)" : ""}`}
                </option>
              ))}
              <option value="none">{NOT_RECORDED_LABEL}</option>
            </select>
          </label>
        ) : null}
        <button type="submit" className="bh-btn bh-btn--primary">
          Search
        </button>
      </form>

      <div className="bh-chips">
        <span className="bh-chips__group" role="group" aria-label="Bill status">
          {STATUS_CHIPS.map((c) => (
            <button
              key={c.value || "all"}
              type="button"
              className={`bh-chip${status === c.value ? " is-on" : ""}`}
              aria-pressed={status === c.value}
              onClick={() => setStatus(c.value)}
            >
              {c.label}
            </button>
          ))}
        </span>
        <span className="bh-chips__label" aria-hidden="true">
          Paid by
        </span>
        <span className="bh-chips__group" role="group" aria-label="Paid by">
          {METHOD_CHIPS.map((c) => (
            <button
              key={c.value || "any"}
              type="button"
              className={`bh-chip${method === c.value ? " is-on" : ""}`}
              aria-pressed={method === c.value}
              onClick={() => setMethod(c.value)}
            >
              {c.label}
            </button>
          ))}
        </span>
      </div>

      {totals && !offline ? (
        <TotalsBar
          totals={totals}
          currency={bills[0]?.currency_code}
          // "All" sums open and void bills too: say so, so nobody reads it as takings.
          note={status === "" ? "includes open and void bills" : undefined}
        />
      ) : null}

      {offline ? (
        <p className="bh-banner" role="status">
          You're offline. Bill history needs a connection.
        </p>
      ) : null}
      {error ? (
        <p className="bh-error" role="alert">
          {error}
        </p>
      ) : null}
      {note ? (
        <p className="bh-note" role="status">
          {note}
        </p>
      ) : null}

      <div className={`bh-body${selected ? " has-detail" : ""}`}>
        <div className="bh-list">
          {loading && bills.length === 0 ? <p className="bh-muted">Loading bills…</p> : null}
          {!loading && bills.length === 0 && !error ? (
            <p className="bh-empty">No bills match these filters.</p>
          ) : null}
          <ul>
            {bills.map((b) => (
              <li key={b.id}>
                <button
                  type="button"
                  className={`bh-row${selected?.id === b.id ? " is-active" : ""}`}
                  onClick={() => void openBill(b.id)}
                >
                  <span className="bh-row-main">
                    <strong>{billLabel(b)}</strong>
                    <span className="bh-muted">
                      {formatDateTime(b.closed_at || b.created_at)}
                      {b.buyer_name ? ` · ${b.buyer_name}` : ""}
                    </span>
                    {waiterLabel(b.taken_by) ? (
                      <span className="bh-muted bh-waiter">{waiterLabel(b.taken_by)}</span>
                    ) : null}
                  </span>
                  <span className="bh-row-side">
                    <span>{formatAmount(b.total, b.currency_code)}</span>
                    <span className={`bh-status bh-status--${b.status}`}>{STATUS_LABEL[b.status]}</span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
          {hasMore ? (
            <button
              type="button"
              className="bh-btn bh-btn--ghost bh-more"
              disabled={loading}
              onClick={() => void load(bills.length)}
            >
              {loading ? "Loading…" : "Load more"}
            </button>
          ) : null}
        </div>
        {detail}
      </div>

      {refundOpen && selected && credit ? (
        <RefundSheet
          api={api}
          bill={selected}
          credit={credit}
          onClose={() => setRefundOpen(false)}
          onDone={(noteId) => {
            setRefundOpen(false);
            setNote("Credit note issued.");
            router.push(creditNoteHref(noteId));
          }}
        />
      ) : null}
    </div>
  );
}

/** "42 bills · ₹18,450.00 · Cash ₹9,200.00 · UPI ₹9,250.00" for the current filters. */
function TotalsBar({ totals, currency, note }: { totals: BillTotals; currency?: string; note?: string }) {
  const cur = currency || "INR";
  const paid = (
    [
      ["Cash", totals.paid.cash],
      ["UPI", totals.paid.upi],
      ["Card", totals.paid.card],
      ["Other", totals.paid.other],
    ] as const
  ).filter(([, v]) => Number(v) !== 0);
  return (
    <p className="bh-totals" role="status">
      <strong>
        {totals.count} bill{totals.count === 1 ? "" : "s"}
      </strong>
      {totals.count ? (
        <>
          <span className="bh-totals__sum">{formatAmount(totals.total, cur)}</span>
          {paid.map(([label, v]) => (
            <span key={label} className="bh-totals__method">
              {label} {formatAmount(v, cur)}
            </span>
          ))}
        </>
      ) : null}
      {note ? <span className="bh-totals__note">{note}</span> : null}
    </p>
  );
}

