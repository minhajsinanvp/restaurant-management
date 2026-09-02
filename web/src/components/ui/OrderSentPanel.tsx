"use client";

import { formatTime12h } from "@/lib/orderTime";

export function orderDisplayNo(id: string): string {
  const hex = id.replace(/-/g, "").slice(-5);
  const n = Number.parseInt(hex, 16);
  if (Number.isNaN(n)) return id.slice(0, 4).toUpperCase();
  return String(n % 10000).padStart(4, "0");
}

export type OrderSentInfo = {
  id: string;
  tableName: string;
  placedAt?: string | null;
  itemCount: number;
};

type Props = {
  open: boolean;
  order: OrderSentInfo | null;
  onBack: () => void;
  onAddMore: () => void;
};

/** Full-panel “Order sent” confirmation matching staff Stitch design. */
export function OrderSentPanel({ open, order, onBack, onAddMore }: Props) {
  if (!open || !order) return null;
  const table = order.tableName || "Table";

  return (
    <div className="order-sent-root" role="dialog" aria-modal="true" aria-labelledby="order-sent-title">
      <div className="order-sent-panel">
        <div className="order-sent-center">
          <div className="order-sent-icon-ring" aria-hidden>
            <div className="order-sent-icon-inner">
              <span className="material-symbols-outlined">check</span>
            </div>
          </div>
          <h2 id="order-sent-title" className="order-sent-title">Order sent</h2>
          <p className="order-sent-sub">Kitchen ticket printed · {table}</p>

          <div className="order-sent-card">
            <div className="order-sent-row">
              <span>Order #</span>
              <strong>{orderDisplayNo(order.id)}</strong>
            </div>
            <div className="order-sent-row">
              <span>Time</span>
              <strong>{formatTime12h(order.placedAt)}</strong>
            </div>
            <div className="order-sent-row">
              <span>Items</span>
              <strong>{order.itemCount}</strong>
            </div>
          </div>
        </div>

        <div className="order-sent-actions">
          <button type="button" className="btn btn-primary order-sent-primary" onClick={onBack}>
            Back to floor
          </button>
          <button type="button" className="btn order-sent-secondary" onClick={onAddMore}>
            Add more to {table}
          </button>
        </div>
      </div>
    </div>
  );
}
