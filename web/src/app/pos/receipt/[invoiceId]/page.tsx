"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { api, ApiError } from "@/lib/pos/api";
import { formatDateTime } from "@/lib/datetime";
import { usePosSession } from "@/lib/pos/usePosSession";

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
  taxable_value?: string;
  tax_amount: string;
  gst_total?: string;
  gst_rate_percent?: string;
  tax_split_halves?: boolean;
  cgst_rate_percent?: string | null;
  sgst_rate_percent?: string | null;
  cgst_amount?: string | null;
  sgst_amount?: string | null;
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
        router.replace("/pos/login");
        return;
      }
      setError(err instanceof ApiError ? err.message : "Load failed");
    }
  }, [params.invoiceId, router]);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/pos/login");
      return;
    }
    void load();
  }, [load, router, session.ready, session.token]);

  const cur = receipt?.currency_code === "INR" ? "₹" : `${receipt?.currency_code || ""} `;

  const fmtRate = (v?: string | null) => {
    if (v == null || v === "") return null;
    const n = Number(v);
    if (Number.isNaN(n)) return null;
    return Number.isInteger(n) ? String(n) : n.toFixed(1).replace(/\.0$/, "");
  };

  const taxBlock = (() => {
    if (!receipt) return null;
    const tax = Number(receipt.tax_amount);
    if (!(tax > 0)) return null;
    const gstRate =
      fmtRate(receipt.gst_rate_percent) ??
      (receipt.cgst_rate_percent != null
        ? String(Number(receipt.cgst_rate_percent) * 2)
        : "5");
    let cgst = receipt.cgst_amount;
    let sgst = receipt.sgst_amount;
    let cgstRate = fmtRate(receipt.cgst_rate_percent);
    let sgstRate = fmtRate(receipt.sgst_rate_percent);
    if (
      (receipt.tax_split_halves === false && !cgst) ||
      (cgst == null && (receipt.currency_code || "INR").toUpperCase() === "INR")
    ) {
      const half = Math.round((tax / 2) * 100) / 100;
      cgst = half.toFixed(2);
      sgst = (tax - half).toFixed(2);
      const halfRate = Number(gstRate) / 2;
      cgstRate = fmtRate(String(halfRate));
      sgstRate = cgstRate;
    }
    if (cgst == null || sgst == null) return { mode: "single" as const, tax };
    return {
      mode: "split" as const,
      taxable: receipt.taxable_value ?? receipt.subtotal,
      gstTotal: receipt.gst_total ?? receipt.tax_amount,
      gstRate,
      cgst: Number(cgst).toFixed(2),
      sgst: Number(sgst).toFixed(2),
      cgstRate: cgstRate ?? "2.5",
      sgstRate: sgstRate ?? "2.5",
    };
  })();

  return (
    <div className="receipt-page">
      <div className="receipt-toolbar no-print">
        <Link className="btn btn-ghost" href="/pos/floor">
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
              <div>{formatDateTime(receipt.closed_at)}</div>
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
            {taxBlock?.mode === "split" ? (
              <>
                <div>
                  <span>Taxable value</span>
                  <span>
                    {cur}
                    {Number(taxBlock.taxable).toFixed(2)}
                  </span>
                </div>
                <div>
                  <span>GST total @ {taxBlock.gstRate}%</span>
                  <span>
                    (+) {cur}
                    {Number(taxBlock.gstTotal).toFixed(2)}
                  </span>
                </div>
                <div>
                  <span>SGST ({taxBlock.sgstRate}%)</span>
                  <span>
                    {cur}
                    {taxBlock.sgst}
                  </span>
                </div>
                <div>
                  <span>CGST ({taxBlock.cgstRate}%)</span>
                  <span>
                    {cur}
                    {taxBlock.cgst}
                  </span>
                </div>
              </>
            ) : taxBlock?.mode === "single" ? (
              <div>
                <span>Tax</span>
                <span>
                  {cur}
                  {receipt.tax_amount}
                </span>
              </div>
            ) : Number(receipt.subtotal) > 0 ? (
              <div>
                <span>Subtotal</span>
                <span>
                  {cur}
                  {receipt.subtotal}
                </span>
              </div>
            ) : null}
            <div className="grand">
              <span>Net total</span>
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
