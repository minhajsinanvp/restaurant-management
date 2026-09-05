"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  BillingBillPanel,
  type BillLine,
} from "@/components/admin/BillingBillPanel";
import { OrderComposer } from "@/components/admin/OrderComposer";
import { QuickBillPanel } from "@/components/admin/QuickBillPanel";
import { apiFetch, unwrapList, type Paginated } from "@/lib/api";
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

type Order = {
  id: string;
  table_id: string;
  table_name: string;
  status: string;
  items: { id: string; name: string; qty: number; unit_price: number; note?: string | null }[];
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

function formatMoney(n: number) {
  return `₹${n.toLocaleString("en-IN")}`;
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
  const [selected, setSelected] = useState<string>("");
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
    const [t, o, s] = await Promise.all([
      apiFetch<Paginated<Table> | Table[]>("/tables/"),
      apiFetch<Paginated<Order> | Order[]>("/orders/"),
      apiFetch<Settings>("/settings").catch((): Settings => ({ tax_percent: 5, tax_inclusive: false })),
    ]);
    setTables(unwrapList(t));
    setOrders(unwrapList(o));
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
    if (tables.some((t) => t.id === initialTableId)) setSelected(initialTableId);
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

  const openOrders = useMemo(
    () => orders.filter((o) => !["PAID", "CANCELLED"].includes(o.status)),
    [orders],
  );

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

  const selectedTable = tables.find((t) => t.id === selected) || null;

  const lines: BillLine[] = useMemo(() => {
    if (!selected) return [];
    const out: BillLine[] = [];
    for (const o of openOrders.filter((x) => x.table_id === selected)) {
      for (const item of o.items) {
        out.push({
          orderId: o.id,
          itemId: item.id,
          name: item.name,
          qty: item.qty,
          unit_price: item.unit_price,
          note: item.note,
        });
      }
    }
    return out;
  }, [openOrders, selected]);

  useEffect(() => {
    if (selected && !billable.some((t) => t.id === selected)) {
      // Don't clear selection while adding items — table stays open for return.
      if (!composing) setSelected("");
    }
  }, [billable, selected, composing]);

  return (
    <>
      {embedded ? (
        <p className="meta-line bill-quick-bar">
          Tap a table to bill — walk-ins use Quick bill above · {billable.length} open
        </p>
      ) : (
        <div className="page-head">
          <div>
            <h1>Billing</h1>
            <p>
              Tap a table to open the bill — or quick-bill walk-ins · {billable.length} open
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

      <div className="field bill-filter">
        <label htmlFor="bill-table-filter">Find table</label>
        <input
          id="bill-table-filter"
          type="search"
          placeholder="Table name…"
          value={tableFilter}
          onChange={(e) => setTableFilter(e.target.value)}
          autoComplete="off"
        />
      </div>

      <div className="bill-board">
        <div className="bill-tables">
          {billable.length === 0 ? (
            <div className="empty-state">
              <span className="material-symbols-outlined empty-state-icon" aria-hidden>
                payments
              </span>
              <strong>No tables to bill</strong>
              <p>Busy tables with open orders show here.</p>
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
