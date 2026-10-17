"use client";

import "@/styles/bills.css";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { ApiError } from "@/lib/apiCore";
import {
  formatAmount,
  getCreditNoteReceipt,
  type ApiFn,
  type CreditNoteReceipt,
} from "@/lib/bills";
import { formatDateTime } from "@/lib/datetime";
import { isPricedModifier, lineModifiers } from "@/lib/lineModifiers";

const WIDTH_KEY = "meelmate.creditNote.paper";

/** Supplier snapshot uses `address_lines` (same shape as the bill receipt). */
function supplierAddress(s: CreditNoteReceipt["supplier"]): string[] {
  if (Array.isArray(s.address_lines)) return s.address_lines.filter(Boolean);
  return [s.address_line1, s.address_line2, s.city, s.pincode].filter((v): v is string => !!v);
}

function rate(v: string): string {
  return `${Number(v)}%`;
}

/** Printable CREDIT NOTE (58/80 mm). Renders server data only — no client maths. */
export function CreditNoteSlip({
  api,
  noteId,
  backHref,
}: {
  api: ApiFn;
  noteId: string;
  backHref: string;
}) {
  const [data, setData] = useState<CreditNoteReceipt | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [paper, setPaper] = useState<"80" | "58">("80");

  useEffect(() => {
    try {
      const saved = window.localStorage.getItem(WIDTH_KEY);
      if (saved === "58" || saved === "80") setPaper(saved);
    } catch {
      /* private mode */
    }
  }, []);

  const load = useCallback(async () => {
    try {
      setData(await getCreditNoteReceipt(api, noteId));
      setError(null);
    } catch (err) {
      setError(
        err instanceof ApiError && err.status === 0
          ? "You're offline. Connect to load this credit note."
          : err instanceof Error
            ? err.message
            : "Could not load credit note",
      );
    }
  }, [api, noteId]);

  useEffect(() => {
    void load();
  }, [load]);

  function choosePaper(next: "80" | "58") {
    setPaper(next);
    try {
      window.localStorage.setItem(WIDTH_KEY, next);
    } catch {
      /* private mode */
    }
  }

  const cur = data?.currency_code || "INR";
  const s = data?.supplier ?? {};
  const b = data?.buyer ?? {};

  return (
    <div className={`cn-page cn-paper-${paper}`}>
      <style>{`@media print { @page { size: ${paper}mm auto; margin: 0; } }`}</style>
      <div className="cn-toolbar no-print">
        <Link className="bh-btn bh-btn--ghost" href={backHref}>
          Back to bills
        </Link>
        <div className="bh-chips" role="group" aria-label="Paper width">
          {(["58", "80"] as const).map((w) => (
            <button
              key={w}
              type="button"
              className={`bh-chip${paper === w ? " is-on" : ""}`}
              aria-pressed={paper === w}
              onClick={() => choosePaper(w)}
            >
              {w} mm
            </button>
          ))}
        </div>
        <button
          type="button"
          className="bh-btn bh-btn--primary"
          disabled={!data}
          onClick={() => window.print()}
        >
          Print
        </button>
      </div>
      {error ? (
        <p className="bh-error no-print" role="alert">
          {error}
        </p>
      ) : null}
      {!data && !error ? <p className="bh-muted no-print">Loading credit note…</p> : null}
      {data ? (
        <article className="cn-slip" aria-label={`Credit note ${data.credit_note_number}`}>
          <header className="cn-center">
            <strong className="cn-shop">{s.legal_name || s.trade_name || ""}</strong>
            {s.trade_name && s.trade_name !== s.legal_name ? <div>{s.trade_name}</div> : null}
            {supplierAddress(s).map((ln) => (
              <div key={ln}>{ln}</div>
            ))}
            {s.state_name ? (
              <div>
                State: {s.state_name}
                {s.state_code ? ` (${s.state_code})` : ""}
              </div>
            ) : null}
            {s.phone ? <div>Ph: {s.phone}</div> : null}
            {s.gstin ? <div>GSTIN {s.gstin}</div> : null}
            {s.fssai_license ? <div>FSSAI {s.fssai_license}</div> : null}
            <h1 className="cn-title">{data.document_title}</h1>
            {data.is_duplicate ? <div className="cn-dup">DUPLICATE</div> : null}
          </header>
          <div className="cn-sec">
            <div className="cn-row">
              <span>Credit note</span>
              <span>{data.credit_note_number}</span>
            </div>
            <div className="cn-row">
              <span>Date</span>
              <span>{formatDateTime(data.issued_at)}</span>
            </div>
            <div className="cn-row">
              <span>Against invoice</span>
              <span>{data.original_invoice_number}</span>
            </div>
            {data.original_invoice_date ? (
              <div className="cn-row">
                <span>Invoice date</span>
                <span>{formatDateTime(data.original_invoice_date)}</span>
              </div>
            ) : null}
            {data.place_of_supply ? (
              <div className="cn-row">
                <span>Place of supply</span>
                <span>
                  {data.place_of_supply.state_name} ({data.place_of_supply.state_code})
                </span>
              </div>
            ) : null}
            {b.name ? (
              <div className="cn-row">
                <span>Buyer</span>
                <span>{b.name}</span>
              </div>
            ) : null}
            {b.gstin ? (
              <div className="cn-row">
                <span>Buyer GSTIN</span>
                <span>{b.gstin}</span>
              </div>
            ) : null}
          </div>
          <table className="cn-lines">
            <thead>
              <tr>
                <th scope="col">Item</th>
                <th scope="col">Qty</th>
                <th scope="col">Amt</th>
              </tr>
            </thead>
            <tbody>
              {data.lines.map((ln, i) => (
                <tr key={`${ln.name}-${i}`}>
                  <td>
                    {ln.name}
                    {lineModifiers(ln.modifiers).map((m, mi) => (
                      <div key={`${m.name}-${mi}`} className="cn-small cn-mod">
                        + {m.name}
                        {isPricedModifier(m.price) ? ` ${formatAmount(m.price, cur)}` : ""}
                      </div>
                    ))}
                    <div className="cn-small">
                      {ln.hsn_sac_code ? `HSN/SAC ${ln.hsn_sac_code} · ` : ""}
                      Taxable {formatAmount(ln.taxable_value, cur)}
                    </div>
                  </td>
                  <td>{ln.value_only ? "—" : ln.quantity}</td>
                  <td>{formatAmount(ln.line_total, cur)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="cn-sec">
            <div className="cn-sec-title">Tax reversed</div>
            {data.tax_summary.map((t) => (
              <div key={t.rate_percent} className="cn-tax">
                <div className="cn-row">
                  <span>Taxable @ {rate(t.rate_percent)}</span>
                  <span>{formatAmount(t.taxable_value, cur)}</span>
                </div>
                {Number(t.igst_amount) > 0 ? (
                  <div className="cn-row">
                    <span>IGST</span>
                    <span>{formatAmount(t.igst_amount, cur)}</span>
                  </div>
                ) : (
                  <>
                    <div className="cn-row">
                      <span>CGST {rate(String(Number(t.rate_percent) / 2))}</span>
                      <span>{formatAmount(t.cgst_amount, cur)}</span>
                    </div>
                    <div className="cn-row">
                      <span>SGST {rate(String(Number(t.rate_percent) / 2))}</span>
                      <span>{formatAmount(t.sgst_amount, cur)}</span>
                    </div>
                  </>
                )}
              </div>
            ))}
            {Number(data.round_off) !== 0 ? (
              <div className="cn-row">
                <span>Round off</span>
                <span>{formatAmount(data.round_off, cur)}</span>
              </div>
            ) : null}
            <div className="cn-row cn-grand">
              <span>Total credit</span>
              <span>{formatAmount(data.total, cur)}</span>
            </div>
          </div>
          <div className="cn-sec">
            <div className="cn-row">
              <span>Reason</span>
              <span>{data.reason_label}</span>
            </div>
            {data.reason_note ? <div className="cn-small">{data.reason_note}</div> : null}
            <div className="cn-row">
              <span>Refund</span>
              <span>{data.refund_method_label}</span>
            </div>
            {data.approved_by ? (
              <div className="cn-row">
                <span>Approved by</span>
                <span>{data.approved_by}</span>
              </div>
            ) : null}
          </div>
          <footer className="cn-center cn-small">
            Issued under Section 34, CGST Act. Original invoice unchanged.
          </footer>
        </article>
      ) : null}
    </div>
  );
}
