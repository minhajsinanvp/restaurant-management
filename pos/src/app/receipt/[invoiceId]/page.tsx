"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { api, ApiError } from "@/lib/api";
import { usePosSession } from "@/lib/usePosSession";

type Receipt = {
  shop_name: string;
  shop_code: string;
  currency_code: string;
  invoice_number: string;
  status: string;
  closed_at: string | null;
  table_label: string;
  order_number: string | null;
  lines: {
    name: string;
    quantity: string;
    unit_price: string;
    line_total: string;
  }[];
  subtotal: string;
  discount_amount?: string;
  discount_reason?: string;
  service_charge_amount?: string;
  tax_amount: string;
  total: string;
  payments: { method: string; amount: string; reference: string }[];
  footer: string;
};

export default function ReceiptPage() {
  const params = useParams<{ invoiceId: string }>();
  const router = useRouter();
  const session = usePosSession();
  const [receipt, setReceipt] = useState<Receipt | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const data = await api<Receipt>(`/billing/invoices/${params.invoiceId}/receipt/`);
      setReceipt(data);
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/login");
        return;
      }
      setError(err instanceof ApiError ? err.message : "Load failed");
    }
  }, [params.invoiceId, router]);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/login");
      return;
    }
    void load();
  }, [load, router, session.ready, session.token]);

  const cur = receipt?.currency_code === "INR" ? "₹" : `${receipt?.currency_code || ""} `;

  return (
    <div className="receipt-page">
      <div className="receipt-toolbar no-print">
        <Link className="btn btn-ghost" href="/floor">
          Back to floor
        </Link>
        <button
          type="button"
          className="btn btn-primary"
          disabled={!receipt}
          onClick={() => window.print()}
        >
          Print / Save PDF
        </button>
      </div>
      {error ? <div className="error no-print">{error}</div> : null}
      {receipt ? (
        <article className="receipt-slip">
          <header>
            <h1>{receipt.shop_name}</h1>
            <p>{receipt.shop_code}</p>
          </header>
          <div className="meta">
            <div>Bill {receipt.invoice_number}</div>
            {receipt.order_number ? <div>Order {receipt.order_number}</div> : null}
            {receipt.table_label ? <div>Table {receipt.table_label}</div> : null}
            {receipt.closed_at ? (
              <div>{new Date(receipt.closed_at).toLocaleString()}</div>
            ) : null}
            <div>Status {receipt.status}</div>
          </div>
          <table>
            <thead>
              <tr>
                <th>Item</th>
                <th>Qty</th>
                <th>Amt</th>
              </tr>
            </thead>
            <tbody>
              {receipt.lines.map((line, i) => (
                <tr key={`${line.name}-${i}`}>
                  <td>
                    {line.name}
                    <div className="unit">
                      {cur}
                      {line.unit_price}
                    </div>
                  </td>
                  <td>{line.quantity}</td>
                  <td>
                    {cur}
                    {line.line_total}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="totals">
            <div>
              <span>Subtotal</span>
              <span>
                {cur}
                {receipt.subtotal}
              </span>
            </div>
            {Number(receipt.discount_amount || 0) > 0 ? (
              <div>
                <span>
                  Discount
                  {receipt.discount_reason ? ` (${receipt.discount_reason})` : ""}
                </span>
                <span>
                  −{cur}
                  {receipt.discount_amount}
                </span>
              </div>
            ) : null}
            {Number(receipt.service_charge_amount || 0) > 0 ? (
              <div>
                <span>Service</span>
                <span>
                  {cur}
                  {receipt.service_charge_amount}
                </span>
              </div>
            ) : null}
            <div>
              <span>Tax</span>
              <span>
                {cur}
                {receipt.tax_amount}
              </span>
            </div>
            <div className="grand">
              <span>Total</span>
              <span>
                {cur}
                {receipt.total}
              </span>
            </div>
          </div>
          <div className="pays">
            {receipt.payments.map((p, i) => (
              <div key={`${p.method}-${i}`}>
                {p.method.toUpperCase()} {cur}
                {p.amount}
                {p.reference ? ` · ${p.reference}` : ""}
              </div>
            ))}
          </div>
          <footer>{receipt.footer}</footer>
        </article>
      ) : !error ? (
        <p className="muted no-print">Loading receipt…</p>
      ) : null}
    </div>
  );
}
