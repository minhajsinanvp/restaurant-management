"use client";

import { useEffect, useMemo, useState } from "react";
import {
  CashTenderPanel,
  cashTenderBlocksClose,
  parseCashTendered,
} from "@/components/admin/CashTenderPanel";
import { apiFetch } from "@/lib/api";
import { computeBillTax } from "@/lib/tax";

export type DashOrder = {
  id: string;
  table_id: string;
  table_name: string;
  status: string;
  placed_at: string;
  staff_name?: string | null;
  note?: string | null;
  items: { name: string; qty: number; unit_price: number }[];
};

type Props = {
  open: boolean;
  orderId: string | null;
  tableId: string | null;
  orders: DashOrder[];
  onClose: () => void;
  onChanged: () => void;
};

const STATUS_BADGE: Record<string, string> = {
  OPEN: "badge-info",
  SENT: "badge-warn",
  READY: "badge-warn",
  TAKEN: "badge-ok",
  SERVED: "badge-warn",
  PAID: "badge-ok",
  CANCELLED: "badge-bad",
};

function formatMoney(n: number) {
  return `₹${n.toLocaleString("en-IN")}`;
}

function orderTotal(items: DashOrder["items"]) {
  return items.reduce((s, i) => s + i.unit_price * i.qty, 0);
}

function statusLabel(status: string) {
  if (status === "SENT" || status === "READY" || status === "TAKEN") return "Unserved";
  if (status === "SERVED") return "Served";
  return status;
}

export function DashboardOrderPanel({
  open,
  orderId,
  tableId,
  orders,
  onClose,
  onChanged,
}: Props) {
  const [focusOrderId, setFocusOrderId] = useState<string | null>(orderId);
  const [method, setMethod] = useState("CASH");
  const [cashGiven, setCashGiven] = useState("");
  const [taxPercent, setTaxPercent] = useState(5);
  const [taxInclusive, setTaxInclusive] = useState(false);
  const [cgstPercent, setCgstPercent] = useState(2.5);
  const [sgstPercent, setSgstPercent] = useState(2.5);
  const [cgstLabel, setCgstLabel] = useState("CGST");
  const [sgstLabel, setSgstLabel] = useState("SGST");
  const [busy, setBusy] = useState(false);
  const [billError, setBillError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setFocusOrderId(orderId);
    setMethod("CASH");
    setCashGiven("");
    setBillError(null);
    apiFetch<{
      tax_percent: number;
      tax_inclusive?: boolean;
      cgst_percent?: number;
      sgst_percent?: number;
      cgst_label?: string;
      sgst_label?: string;
    }>("/settings")
      .then((s) => {
        const total = s.tax_percent ?? 5;
        setTaxPercent(total);
        setTaxInclusive(Boolean(s.tax_inclusive));
        setCgstPercent(s.cgst_percent ?? total / 2);
        setSgstPercent(s.sgst_percent ?? total / 2);
        setCgstLabel(s.cgst_label || "CGST");
        setSgstLabel(s.sgst_label || "SGST");
      })
      .catch(() => {});
  }, [open, orderId]);

  useEffect(() => {
    if (!open) return;
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") onClose();
    }
    document.body.classList.add("admin-drawer-open");
    window.addEventListener("keydown", onKey);
    return () => {
      document.body.classList.remove("admin-drawer-open");
      window.removeEventListener("keydown", onKey);
    };
  }, [open, onClose]);

  const resolvedTableId = useMemo(() => {
    if (tableId) return tableId;
    const o = orders.find((x) => x.id === orderId);
    return o?.table_id ?? null;
  }, [tableId, orderId, orders]);

  const tableOrders = useMemo(() => {
    if (!resolvedTableId) return [];
    return orders.filter(
      (o) =>
        o.table_id === resolvedTableId &&
        !["PAID", "CANCELLED"].includes(o.status),
    );
  }, [orders, resolvedTableId]);

  const focusOrder =
    tableOrders.find((o) => o.id === focusOrderId) ??
    tableOrders[0] ??
    orders.find((o) => o.id === orderId) ??
    null;

  const tableName = focusOrder?.table_name ?? tableOrders[0]?.table_name ?? "Table";
  const subtotal = tableOrders.reduce((s, o) => s + orderTotal(o.items), 0);
  const { tax, due: billTotal, cgst, sgst, taxableValue } = computeBillTax(
    subtotal,
    0,
    taxPercent,
    taxInclusive,
    { cgstPercent, sgstPercent },
  );
  const canCloseBill = tableOrders.length > 0 && resolvedTableId;
  const blockClose = method === "CASH" && cashTenderBlocksClose(billTotal, cashGiven);

  async function updateStatus(id: string, status: string) {
    setBusy(true);
    try {
      await apiFetch(`/orders/${id}/`, { method: "PATCH", body: JSON.stringify({ status }) });
      onChanged();
    } finally {
      setBusy(false);
    }
  }

  async function closeBill() {
    if (!resolvedTableId || !canCloseBill || blockClose) return;
    setBusy(true);
    setBillError(null);
    try {
      const body: { table_id: string; method: string; amount_tendered?: number } = {
        table_id: resolvedTableId,
        method,
      };
      if (method === "CASH") {
        const tendered = parseCashTendered(cashGiven);
        if (tendered != null) body.amount_tendered = tendered;
      }
      await apiFetch("/billing/close", {
        method: "POST",
        body: JSON.stringify(body),
      });
      onChanged();
      onClose();
    } catch (e) {
      setBillError(e instanceof Error ? e.message : "Could not close bill");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className={`drawer-root${open ? " open" : ""}`} aria-hidden={!open}>
      <button
        type="button"
        className="drawer-backdrop"
        aria-label="Close panel"
        onClick={onClose}
        tabIndex={open ? 0 : -1}
      />
      <aside
        className="drawer drawer-wide"
        role="dialog"
        aria-modal="true"
        aria-labelledby="dash-order-title"
      >
        <div className="drawer-form">
          <div className="drawer-head">
            <h2 id="dash-order-title">{tableName}</h2>
            <button type="button" className="icon-btn drawer-close" onClick={onClose} aria-label="Close">
              <span className="material-symbols-outlined">close</span>
            </button>
          </div>

          <div className="drawer-body">
            {!focusOrder && !tableOrders.length ? (
              <p className="dash-empty" style={{ margin: 0 }}>
                No open order for this table.
              </p>
            ) : (
              <>
                {tableOrders.length > 1 ? (
                  <div className="field" style={{ marginBottom: 16 }}>
                    <label>Orders on this table</label>
                    <div className="dash-order-tabs">
                      {tableOrders.map((o) => (
                        <button
                          key={o.id}
                          type="button"
                          className={`dash-order-tab${focusOrder?.id === o.id ? " is-active" : ""}`}
                          onClick={() => setFocusOrderId(o.id)}
                        >
                          {statusLabel(o.status)} · {formatMoney(orderTotal(o.items))}
                        </button>
                      ))}
                    </div>
                  </div>
                ) : null}

                {focusOrder ? (
                  <>
                    <div className="dash-order-meta">
                      <span className={`badge ${STATUS_BADGE[focusOrder.status] ?? ""}`}>
                        {statusLabel(focusOrder.status)}
                      </span>
                      <span className="meta-line">
                        {new Date(focusOrder.placed_at).toLocaleTimeString("en-IN", {
                          hour: "numeric",
                          minute: "2-digit",
                        })}
                        {focusOrder.staff_name ? ` · ${focusOrder.staff_name}` : ""}
                      </span>
                    </div>

                    {focusOrder.note ? (
                      <p className="meta-line" style={{ marginTop: 8 }}>
                        Note: {focusOrder.note}
                      </p>
                    ) : null}

                    <ul className="dash-order-items">
                      {focusOrder.items.map((item, idx) => (
                        <li key={`${focusOrder.id}-${idx}`}>
                          <span>
                            <strong>{item.qty}×</strong> {item.name || "Item"}
                          </span>
                          <span>{formatMoney(item.unit_price * item.qty)}</span>
                        </li>
                      ))}
                    </ul>

                    <p className="dash-order-subtotal">
                      Order total <strong>{formatMoney(orderTotal(focusOrder.items))}</strong>
                    </p>

                    <div className="dash-order-actions">
                      {focusOrder.status === "SENT" ||
                      focusOrder.status === "READY" ||
                      focusOrder.status === "TAKEN" ? (
                        <button
                          type="button"
                          className="btn btn-primary"
                          disabled={busy}
                          onClick={() => updateStatus(focusOrder.id, "SERVED")}
                        >
                          Served
                        </button>
                      ) : null}
                      {focusOrder.status === "SERVED" ? (
                        <button
                          type="button"
                          className="btn btn-ghost"
                          disabled={busy}
                          onClick={() => updateStatus(focusOrder.id, "SENT")}
                        >
                          Unserved
                        </button>
                      ) : null}
                    </div>
                  </>
                ) : null}

                {canCloseBill ? (
                  <div className="dash-bill-block">
                    <h3>Billing</h3>
                    <p className="stat-value" style={{ fontSize: 28, margin: "4px 0 8px" }}>
                      {formatMoney(billTotal)}
                    </p>
                    <p className="meta-line" style={{ marginBottom: 12 }}>
                      {tableOrders.length} open order{tableOrders.length === 1 ? "" : "s"}
                      {tax > 0
                        ? ` · taxable ${formatMoney(taxableValue)} · GST ${formatMoney(tax)} (${sgstLabel} ${formatMoney(sgst)} + ${cgstLabel} ${formatMoney(cgst)})`
                        : ""}
                    </p>
                    <div className="field">
                      <label>Payment method</label>
                      <select value={method} onChange={(e) => setMethod(e.target.value)} disabled={busy}>
                        <option value="CASH">Cash</option>
                        <option value="UPI">UPI</option>
                        <option value="CARD">Card</option>
                        <option value="OTHER">Other</option>
                      </select>
                    </div>
                    {method === "CASH" ? (
                      <CashTenderPanel
                        billTotal={billTotal}
                        cashGiven={cashGiven}
                        onCashGivenChange={setCashGiven}
                        disabled={busy}
                      />
                    ) : null}
                    {billError ? (
                      <p className="cash-tender-balance is-short">{billError}</p>
                    ) : null}
                    <button
                      type="button"
                      className="btn btn-primary"
                      style={{ marginTop: 8, width: "100%" }}
                      disabled={busy || blockClose}
                      onClick={closeBill}
                    >
                      {busy ? "Closing…" : "Close bill"}
                    </button>
                  </div>
                ) : null}
              </>
            )}
          </div>

          <div className="drawer-foot">
            <button type="button" className="btn btn-ghost" onClick={onClose}>
              Close
            </button>
          </div>
        </div>
      </aside>
    </div>
  );
}
