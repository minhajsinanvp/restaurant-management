"use client";

import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { PosTopBar } from "@/components/pos/PosTopBar";
import { ReceiptView } from "@/components/pos/ReceiptView";
import { consumeJustReprinted } from "@/lib/bills";
import { isApprovalCancelled, withManagerApproval } from "@/lib/managerApproval";
import { api, ApiError } from "@/lib/pos/api";
import { receiptPaper, type Receipt } from "@/lib/receipt";
import { usePosSession } from "@/lib/pos/usePosSession";

export default function ReceiptPage() {
  const params = useParams<{ invoiceId: string }>();
  const router = useRouter();
  const session = usePosSession();
  const [receipt, setReceipt] = useState<Receipt | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [printing, setPrinting] = useState(false);
  /**
   * GET receipt is read-only. Printing a closed bill's ORIGINAL claims it once via
   * POST …/receipt/print/; any later copy goes through POST …/reprint/ (PIN for
   * non-managers). `justReprinted`: Bills already reprinted it — print that copy once.
   */
  const [justReprinted, setJustReprinted] = useState(false);

  const load = useCallback(async () => {
    try {
      const data = await api<Receipt>(`/billing/invoices/${params.invoiceId}/receipt/`);
      setReceipt(data);
      setJustReprinted(Boolean(data.is_duplicate) && consumeJustReprinted(params.invoiceId));
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/pos/login");
        return;
      }
      if (err instanceof ApiError) {
        setError(err.requestId ? `${err.message} (ref ${err.requestId})` : err.message);
      } else {
        setError("Could not load the bill — check your connection and retry");
      }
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

  async function reprintCopy(current: Receipt) {
    // Copy of a closed bill: counted as a reprint (audited, PIN for non-managers).
    const data = await withManagerApproval(
      "reprint",
      (headers) =>
        api<Receipt>(`/billing/invoices/${params.invoiceId}/reprint/`, {
          method: "POST",
          body: {},
          headers,
        }),
      {
        objectType: "Invoice",
        objectId: params.invoiceId,
        description: `Reprint ${current.invoice_number} (prints as DUPLICATE)`,
      },
    );
    setReceipt(data);
  }

  async function print() {
    const current = receipt;
    if (!current) return;
    if (current.status !== "closed") {
      // Pre-bill: tell the server the guest has it, so paying can skip the second print when the
      // shop wants that (quick-bill.md § Second print after a pre-bill). Offline still prints.
      setPrinting(true);
      try {
        await api<Receipt>(`/billing/invoices/${params.invoiceId}/receipt/print/`, { method: "POST", body: {} });
      } catch {
        /* best effort: the slip matters more than the marker */
      } finally {
        setPrinting(false);
      }
      window.print();
      return;
    }
    if (justReprinted) {
      setJustReprinted(false); // the copy Bills already reprinted, once
      window.print();
      return;
    }
    setPrinting(true);
    setError(null);
    try {
      if (!current.is_duplicate) {
        // First print of the original: claim it atomically.
        // Claimed ⇔ the returned copy is not a duplicate (meta.claimed mirrors it).
        const data = await api<Receipt>(`/billing/invoices/${params.invoiceId}/receipt/print/`, {
          method: "POST",
          body: {},
        });
        setReceipt(data);
        if (data.is_duplicate) {
          // Someone else printed the original meanwhile → this one is a reprint.
          await reprintCopy(data);
        }
      } else {
        await reprintCopy(current);
      }
      // Let React paint the (ORIGINAL or DUPLICATE) copy before the print dialog opens.
      window.setTimeout(() => window.print(), 50);
    } catch (err) {
      if (isApprovalCancelled(err)) return;
      setError(err instanceof ApiError ? err.message : "Print failed");
    } finally {
      setPrinting(false);
    }
  }

  const r = receipt;
  // The Bills printer's paper, set by superadmin (receipt.md § UI); no per-device toggle.
  const paper = receiptPaper(r);

  return (
    <div className="receipt-page">
      {/* Thermal paper width for the browser print dialog */}
      <style>{`@media print { @page { size: ${paper}mm auto; margin: 0; } }`}</style>
      {/* The same top bar as every POS screen (never printed). */}
      <div className="receipt-bar no-print">
        <PosTopBar subtitle="Receipt" />
      </div>
      <div className="receipt-toolbar no-print">
        {/* Back to wherever we came from (ticket for a pre-bill, bills after a reprint). */}
        <button
          type="button"
          className="btn btn-ghost"
          onClick={() => (window.history.length > 1 ? router.back() : router.push("/pos/floor"))}
        >
          Back
        </button>
        <button
          type="button"
          className="btn btn-primary"
          disabled={!r || printing}
          onClick={() => void print()}
        >
          {printing
            ? "Printing…"
            : r && r.status === "closed" && r.is_duplicate && !justReprinted
              ? "Reprint (duplicate)"
              : "Print / Save PDF"}
        </button>
      </div>
      {error ? (
        <div className="error no-print" role="alert">
          {error}{" "}
          <button type="button" className="btn btn-ghost" onClick={() => void load()}>
            Retry
          </button>
        </div>
      ) : null}
      {r ? (
        <ReceiptView receipt={r} paper={paper} />
      ) : !error ? (
        <p className="muted no-print">Loading bill…</p>
      ) : null}
    </div>
  );
}
