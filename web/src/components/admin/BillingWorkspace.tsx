"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  BillingBillPanel,
  type BillLine,
} from "@/components/admin/BillingBillPanel";
import { OrderComposer } from "@/components/admin/OrderComposer";
import { QuickBillPanel } from "@/components/admin/QuickBillPanel";
import { apiFetch, unwrapList, type Paginated } from "@/lib/api";
import { formatTime12h } from "@/lib/orderTime";
import { useIntervalPoll } from "@/lib/useIntervalPoll";
import "@/styles/admin-billing.css";
import "@/styles/admin-pos.css";

type Table = {
  id: string;
  name: string;
  status: string;
  area_name?: string | null;
  floor_id?: string | null;
};

type OrderItem = {
  id: string;
  name: string;
  qty: number;
  unit_price: number;
  note?: string | null;
};

type Order = {
  id: string;
  table_id: string;
  table_name: string;
  status: string;
  placed_at?: string | null;
  closed_at?: string | null;
  bill_printed_at?: string | null;
  payment_amount?: number | null;
  payment_method?: string | null;
  paid_at?: string | null;
  discount_amount?: number | null;
  items: OrderItem[];
};

type Settings = {
  tax_percent: number;
  tax_inclusive?: boolean;
  cgst_percent?: number;
  sgst_percent?: number;
  cgst_label?: string;
  sgst_label?: string;
  discount_pin_percent?: number;
};

type BillListTab = "pending" | "paid";

function formatMoney(n: number) {
  return `₹${n.toLocaleString("en-IN")}`;
}

function methodLabel(method?: string | null) {
  if (!method) return "—";
  const map: Record<string, string> = {
    CASH: "Cash",
    UPI: "UPI",
    CARD: "Card",
    OTHER: "Other",
  };
  return map[method] || method;
}

function orderPaidAmount(o: Order): number {
  if (typeof o.payment_amount === "number") return o.payment_amount;
  return o.items.reduce((a, i) => a + i.unit_price * i.qty, 0);
}

function startOfLocalDayMs() {
  const d = new Date();
  d.setHours(0, 0, 0, 0);
  return d.getTime();
}

function isPaidToday(o: Order) {
  const iso = o.paid_at || o.closed_at;
  if (!iso) return false;
  const t = Date.parse(iso);
  return !Number.isNaN(t) && t >= startOfLocalDayMs();
}

type Props = {
  /** Open this table’s bill modal when set (e.g. from ?table=). */
  initialTableId?: string | null;
  /** Hide page-level title when embedded in dashboard tabs. */
  embedded?: boolean;
};

export function BillingWorkspace({ initialTableId = null, embedded = false }: Props) {
  const [tables, setTables] = useState<Table[]>([]);
  const [orders, setOrders] = useState<Order[]>([]);
  const [paidOrders, setPaidOrders] = useState<Order[]>([]);
  const [listTab, setListTab] = useState<BillListTab>("pending");
  const [selected, setSelected] = useState<string>("");
  const [selectedPaidId, setSelectedPaidId] = useState<string | null>(null);
  const [taxPercent, setTaxPercent] = useState(5);
  const [taxInclusive, setTaxInclusive] = useState(false);
  const [cgstPercent, setCgstPercent] = useState(2.5);
  const [sgstPercent, setSgstPercent] = useState(2.5);
  const [cgstLabel, setCgstLabel] = useState("CGST");
  const [sgstLabel, setSgstLabel] = useState("SGST");
  const [discountPinPercent, setDiscountPinPercent] = useState(10);
  const [tableFilter, setTableFilter] = useState("");
  const [composing, setComposing] = useState(false);
  const [composeTableId, setComposeTableId] = useState<string | null>(null);
  const [quickBill, setQuickBill] = useState(false);

  const load = useCallback(async () => {
    const [t, o, paid, s] = await Promise.all([
      apiFetch<Paginated<Table> | Table[]>("/tables/"),
      apiFetch<Paginated<Order> | Order[]>("/orders/?status=OPEN"),
      apiFetch<Paginated<Order> | Order[]>("/orders/?status=PAID"),
      apiFetch<Settings>("/settings").catch((): Settings => ({ tax_percent: 5, tax_inclusive: false })),
    ]);
    setTables(unwrapList(t));
    setOrders(unwrapList(o));
    setPaidOrders(unwrapList(paid));
    const total = s.tax_percent ?? 5;
    setTaxPercent(total);
    setTaxInclusive(Boolean(s.tax_inclusive));
    setCgstPercent(s.cgst_percent ?? total / 2);
    setSgstPercent(s.sgst_percent ?? total / 2);
    setCgstLabel(s.cgst_label || "CGST");
    setSgstLabel(s.sgst_label || "SGST");
    setDiscountPinPercent(s.discount_pin_percent ?? 10);
  }, []);

  useIntervalPoll(load, 5000);

  useEffect(() => {
    if (!initialTableId || tables.length === 0) return;
    if (tables.some((t) => t.id === initialTableId)) {
      setListTab("pending");
      setSelected(initialTableId);
    }
  }, [initialTableId, tables]);

  useEffect(() => {
    if (!selected) return;
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") {
        if (composing) {
          setComposing(false);
          setComposeTableId(null);
          return;
        }
        setSelected("");
      }
    }
    document.body.classList.add("admin-drawer-open");
    window.addEventListener("keydown", onKey);
    return () => {
      document.body.classList.remove("admin-drawer-open");
      window.removeEventListener("keydown", onKey);
    };
  }, [selected, composing]);

  const openOrders = orders;

  const totalsByTable = useMemo(() => {
    const map = new Map<string, number>();
    for (const o of openOrders) {
      const sum = o.items.reduce((a, i) => a + i.unit_price * i.qty, 0);
      map.set(o.table_id, (map.get(o.table_id) || 0) + sum);
    }
    return map;
  }, [openOrders]);

  const billable = useMemo(() => {
    const q = tableFilter.trim().toLowerCase();
    return tables
      .filter((t) => {
        const isCounter = t.name.toLowerCase() === "counter";
        const hasOpen = (totalsByTable.get(t.id) || 0) > 0;
        if (isCounter && !hasOpen) return false;
        return t.status === "OCCUPIED" || t.status === "BILLING" || hasOpen;
      })
      .filter(
        (t) =>
          !q ||
          t.name.toLowerCase().includes(q) ||
          (t.area_name || "").toLowerCase().includes(q),
      )
      .sort((a, b) => {
        const rank = (t: Table) => (t.status === "BILLING" ? 0 : 1);
        return rank(a) - rank(b) || a.name.localeCompare(b.name);
      });
  }, [tables, totalsByTable, tableFilter]);

  const paidToday = useMemo(() => {
    const q = tableFilter.trim().toLowerCase();
    return paidOrders
      .filter(isPaidToday)
      .filter(
        (o) =>
          !q ||
          o.table_name.toLowerCase().includes(q) ||
          methodLabel(o.payment_method).toLowerCase().includes(q),
      )
      .sort((a, b) => {
        const ta = Date.parse(a.paid_at || a.closed_at || "") || 0;
        const tb = Date.parse(b.paid_at || b.closed_at || "") || 0;
        return tb - ta;
      });
  }, [paidOrders, tableFilter]);

  const paidTodayTotal = useMemo(
    () => paidToday.reduce((s, o) => s + orderPaidAmount(o), 0),
    [paidToday],
  );

  const selectedTable = tables.find((t) => t.id === selected) || null;

  const lines: BillLine[] = useMemo(() => {
    if (!selected) return [];
    const tableOrders = openOrders
      .filter((x) => x.table_id === selected)
      .slice()
      .sort((a, b) => {
        const ta = a.placed_at ? Date.parse(a.placed_at) : 0;
        const tb = b.placed_at ? Date.parse(b.placed_at) : 0;
        return ta - tb || a.id.localeCompare(b.id);
      });
    const firstOrderId = tableOrders[0]?.id;
    const hasLaterOrders = tableOrders.length > 1;
    const out: BillLine[] = [];
    for (const o of tableOrders) {
      const isAdded = hasLaterOrders && o.id !== firstOrderId;
      for (const item of o.items) {
        out.push({
          orderId: o.id,
          itemId: item.id,
          name: item.name,
          qty: item.qty,
          unit_price: item.unit_price,
          note: item.note,
          isAdded,
        });
      }
    }
    return out;
  }, [openOrders, selected]);

  const staffBillPrinted = useMemo(
    () =>
      !!selected &&
      openOrders.some((o) => o.table_id === selected && !!o.bill_printed_at),
    [openOrders, selected],
  );

  useEffect(() => {
    if (selected && !billable.some((t) => t.id === selected)) {
      if (!composing) setSelected("");
    }
  }, [billable, selected, composing]);

  function switchListTab(next: BillListTab) {
    setListTab(next);
    setTableFilter("");
    if (next === "paid") {
      setSelected("");
    } else {
      setSelectedPaidId(null);
    }
  }

  return (
    <>
      {embedded ? (
        <p className="meta-line bill-quick-bar">
          {listTab === "pending"
            ? `Pending bills · ${billable.length} open — walk-ins use Quick bill`
            : `Paid today · ${paidToday.length} bills · ${formatMoney(paidTodayTotal)}`}
        </p>
      ) : (
        <div className="page-head">
          <div>
            <h1>Billing</h1>
            <p>
              {listTab === "pending"
                ? `Pending tables · ${billable.length} open`
                : `Paid today · ${paidToday.length} · ${formatMoney(paidTodayTotal)}`}
            </p>
          </div>
          <button type="button" className="btn btn-primary" onClick={() => setQuickBill(true)}>
            <span className="material-symbols-outlined" aria-hidden style={{ fontSize: 18 }}>
              point_of_sale
            </span>
            Quick bill
          </button>
        </div>
      )}

      <div className="bill-list-tabs" role="tablist" aria-label="Bill list">
        <button
          type="button"
          role="tab"
          aria-selected={listTab === "pending"}
          className={`bill-list-tab${listTab === "pending" ? " is-active" : ""}`}
          onClick={() => switchListTab("pending")}
        >
          Pending
          <span className="bill-list-tab-count">{billable.length}</span>
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={listTab === "paid"}
          className={`bill-list-tab${listTab === "paid" ? " is-active" : ""}`}
          onClick={() => switchListTab("paid")}
        >
          Paid today
          <span className="bill-list-tab-count">{paidToday.length}</span>
        </button>
      </div>

      <div className="field bill-filter">
        <label htmlFor="bill-table-filter">
          {listTab === "pending" ? "Find table" : "Find paid bill"}
        </label>
        <input
          id="bill-table-filter"
          type="search"
          placeholder={listTab === "pending" ? "Table name…" : "Table or payment method…"}
          value={tableFilter}
          onChange={(e) => setTableFilter(e.target.value)}
          autoComplete="off"
        />
      </div>

      <div className="bill-board">
        {listTab === "pending" ? (
          <div className="bill-tables">
            {billable.length === 0 ? (
              <div className="bill-empty" role="status">
                <div className="bill-empty-art" aria-hidden>
                  <span className="bill-empty-ring" />
                  <span className="material-symbols-outlined bill-empty-ico bill-empty-ico-table">
                    table_restaurant
                  </span>
                  <span className="material-symbols-outlined bill-empty-ico bill-empty-ico-receipt">
                    receipt_long
                  </span>
                  <span className="material-symbols-outlined bill-empty-ico bill-empty-ico-ok">
                    check_circle
                  </span>
                </div>
                <strong>No pending bills</strong>
                <p>Busy tables with open orders show here when guests are ready to pay.</p>
              </div>
            ) : (
              <div className="bill-table-grid">
                {billable.map((t) => {
                  const total = totalsByTable.get(t.id) || 0;
                  const active = selected === t.id;
                  return (
                    <button
                      key={t.id}
                      type="button"
                      className={`bill-table-tile${active ? " is-active" : ""}${
                        t.status === "BILLING" ? " is-billing" : ""
                      }`}
                      onClick={() => setSelected(t.id)}
                    >
                      <span className="bill-table-name">{t.name}</span>
                      <span className="bill-table-status">
                        {t.status === "BILLING" ? "Ready to bill" : "Busy"}
                      </span>
                      <span className="bill-table-total">{formatMoney(total)}</span>
                      {t.area_name ? (
                        <span className="bill-table-area">{t.area_name}</span>
                      ) : null}
                    </button>
                  );
                })}
              </div>
            )}
          </div>
        ) : (
          <div className="bill-paid-panel">
            <div className="bill-paid-summary">
              <span>Collected today</span>
              <strong className="mono">{formatMoney(paidTodayTotal)}</strong>
            </div>
            {paidToday.length === 0 ? (
              <div className="bill-empty" role="status">
                <div className="bill-empty-art bill-empty-art--paid" aria-hidden>
                  <span className="bill-empty-ring" />
                  <span className="material-symbols-outlined bill-empty-ico bill-empty-ico-table">
                    receipt_long
                  </span>
                  <span className="material-symbols-outlined bill-empty-ico bill-empty-ico-ok">
                    schedule
                  </span>
                </div>
                <strong>No paid bills yet today</strong>
                <p>Closed checks appear here with amount and payment method.</p>
              </div>
            ) : (
              <div className="bill-paid-board">
                {paidToday.map((o) => {
                  const amount = orderPaidAmount(o);
                  const itemCount = o.items.reduce((s, i) => s + i.qty, 0);
                  const open = selectedPaidId === o.id;
                  return (
                    <article
                      key={o.id}
                      className={`bill-paid-card${open ? " is-open" : ""}`}
                    >
                      <header>
                        <strong>{o.table_name}</strong>
                        <span className="badge">Paid</span>
                      </header>
                      <p className="meta bill-paid-card-meta">
                        <span>{formatTime12h(o.paid_at || o.closed_at)}</span>
                        <span>{methodLabel(o.payment_method)}</span>
                        <span>
                          {itemCount} item{itemCount === 1 ? "" : "s"}
                        </span>
                      </p>
                      <ul>
                        {(open ? o.items : o.items.slice(0, 4)).map((item) => (
                          <li key={item.id}>
                            <span className="bill-paid-card-line">
                              <span>
                                {item.name} ×{item.qty}
                              </span>
                              <span className="mono">
                                {formatMoney(item.unit_price * item.qty)}
                              </span>
                            </span>
                            {item.note ? (
                              <em className="order-item-note">{item.note}</em>
                            ) : null}
                          </li>
                        ))}
                        {!open && o.items.length > 4 ? (
                          <li className="bill-paid-card-more">
                            +{o.items.length - 4} more
                          </li>
                        ) : null}
                      </ul>
                      {o.discount_amount ? (
                        <p className="meta-line bill-paid-card-disc">
                          Discount −{formatMoney(o.discount_amount)}
                        </p>
                      ) : null}
                      <footer>
                        <button
                          type="button"
                          className="btn btn-ghost"
                          onClick={() => setSelectedPaidId(open ? null : o.id)}
                        >
                          {open ? "Hide items" : "View items"}
                        </button>
                        <strong className="mono bill-paid-card-total">
                          {formatMoney(amount)}
                        </strong>
                      </footer>
                    </article>
                  );
                })}
              </div>
            )}
          </div>
        )}
      </div>

      <div
        className={`bill-full-modal${selectedTable ? " is-open" : ""}`}
        aria-hidden={!selectedTable || composing}
      >
        <button
          type="button"
          className="bill-full-modal-backdrop"
          aria-label="Close bill"
          onClick={() => setSelected("")}
          tabIndex={selectedTable && !composing ? 0 : -1}
        />
        <div
          className="bill-full-modal-sheet"
          role="dialog"
          aria-modal="true"
          aria-label={selectedTable ? `Bill for ${selectedTable.name}` : "Bill"}
        >
          {selectedTable ? (
            <BillingBillPanel
              tableId={selectedTable.id}
              tableName={selectedTable.name}
              tableStatus={selectedTable.status}
              lines={lines}
              taxPercent={taxPercent}
              taxInclusive={taxInclusive}
              cgstPercent={cgstPercent}
              sgstPercent={sgstPercent}
              cgstLabel={cgstLabel}
              sgstLabel={sgstLabel}
              discountPinPercent={discountPinPercent}
              staffBillPrinted={staffBillPrinted}
              onChanged={load}
              onClosePanel={() => setSelected("")}
              onAddItems={() => {
                setComposeTableId(selectedTable.id);
                setComposing(true);
              }}
            />
          ) : null}
        </div>
      </div>

      {composing ? (
        <div className="bill-add-items-overlay" role="dialog" aria-modal="true" aria-label="Add items">
          <OrderComposer
            open
            mode="add-items"
            initialTableId={composeTableId}
            existingOnBillCount={lines.reduce((s, l) => s + l.qty, 0)}
            existingOnBillTotal={lines.reduce((s, l) => s + l.unit_price * l.qty, 0)}
            onClose={() => {
              setComposing(false);
              setComposeTableId(null);
              void load();
            }}
            onCreated={() => {
              void load();
            }}
          />
        </div>
      ) : null}

      {quickBill ? (
        <QuickBillPanel
          open
          onClose={() => setQuickBill(false)}
          onDone={async () => {
            setQuickBill(false);
            await load();
          }}
        />
      ) : null}
    </>
  );
}
