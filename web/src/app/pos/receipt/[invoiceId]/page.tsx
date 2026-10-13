"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { ReceiptView, type Paper } from "@/components/pos/ReceiptView";
import { api, ApiError } from "@/lib/pos/api";
import type { Receipt } from "@/lib/receipt";
import { usePosSession } from "@/lib/pos/usePosSession";

const PAPER_KEY = "meelmate.receipt.paper";

function readPaper(): Paper {
  try {
    return window.localStorage.getItem(PAPER_KEY) === "58" ? "58" : "80";
  } catch {
    return "80";
  }
}

export default function ReceiptPage() {
  const params = useParams<{ invoiceId: string }>();
  const router = useRouter();
  const session = usePosSession();
  const [receipt, setReceipt] = useState<Receipt | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [paper, setPaper] = useState<Paper>("80");

  useEffect(() => setPaper(readPaper()), []);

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

  function choosePaper(p: Paper) {
    setPaper(p);
    try {
      window.localStorage.setItem(PAPER_KEY, p);
    } catch {
      /* per-device convenience only */
    }
  }

  const r = receipt;

  return (
    <div className="receipt-page">
      {/* Thermal paper width for the browser print dialog */}
      <style>{`@media print { @page { size: ${paper}mm auto; margin: 0; } }`}</style>
      <div className="receipt-toolbar no-print">
        {/* Back to wherever we came from (ticket for a pre-bill, bills after a reprint). */}
        <button
          type="button"
          className="btn btn-ghost"
          onClick={() => (window.history.length > 1 ? router.back() : router.push("/pos/floor"))}
        >
          Back
        </button>
        <Link className="btn btn-ghost" href="/pos/floor">
          Floor
        </Link>
        <div className="rcpt-paper" role="group" aria-label="Paper width">
          {(["58", "80"] as Paper[]).map((p) => (
            <button
              key={p}
              type="button"
              className={`btn ${paper === p ? "btn-secondary" : "btn-ghost"}`}
              aria-pressed={paper === p}
              onClick={() => choosePaper(p)}
            >
              {p} mm
            </button>
          ))}
        </div>
        <button
          type="button"
          className="btn btn-primary"
          disabled={!r}
          onClick={() => window.print()}
        >
          Print / Save PDF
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
