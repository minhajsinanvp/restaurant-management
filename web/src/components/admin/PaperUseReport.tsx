"use client";

import { useEffect, useState } from "react";

import { api, ApiError } from "@/lib/admin/api";
import { opsApi } from "@/lib/admin/opsShops";
import { formatBusinessDate } from "@/lib/datetime";
import { formatMetres, rollsPerWeekText, type PaperUseRow } from "@/lib/printSetup";

const DAYS = 7;

/** "Mon, 9 Nov" from "2026-11-09" (no year: it is always the last week). */
function dayLabel(ymd: string): string {
  return formatBusinessDate(ymd, ymd).replace(/ \d{4}$/, "");
}

/**
 * "Paper used, last 7 days" (print-jobs.md § 5. Paper use report): a small table per printer
 * (date · slips · metres) and "≈ N rolls a week". Admin → Printer (`/print-jobs/paper-use/`)
 * and Superadmin → shop → Printers (`/ops/tenants/<id>/paper-use/`).
 */
export function PaperUseReport({ shopId }: { shopId?: string }) {
  const path = shopId ? `/ops/tenants/${shopId}/paper-use/?days=${DAYS}` : `/print-jobs/paper-use/?days=${DAYS}`;
  const [rows, setRows] = useState<PaperUseRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    api<PaperUseRow[]>(path, shopId ? opsApi : {})
      .then((data) => {
        if (!cancelled) setRows(Array.isArray(data) ? data : []);
      })
      .catch((err) => {
        if (cancelled) return;
        setError(
          err instanceof ApiError
            ? `${err.message}${err.requestId ? ` (Ref: ${err.requestId})` : ""}`
            : "Could not load paper use",
        );
      });
    return () => {
      cancelled = true;
    };
  }, [path, shopId]);

  return (
    <section className="panel" style={{ marginTop: "1rem" }} aria-labelledby="paper-use-head">
      <div className="admin-panel-head">
        <h2 id="paper-use-head">Paper used, last {DAYS} days</h2>
        <p className="muted">Counted from each printed slip by the print app (1.2.6 or newer).</p>
      </div>
      {error ? (
        <div className="error" role="alert">
          {error}
        </div>
      ) : rows === null ? (
        <p className="muted">Loading…</p>
      ) : rows.length === 0 || rows.every((r) => r.days.every((d) => !d.slips)) ? (
        <p className="muted">No paper counted yet.</p>
      ) : (
        <div className="paper-use-grid">
          {rows.map((r) => {
            const rolls = rollsPerWeekText(r.rolls_used, DAYS);
            const days = r.days.filter((d) => d.slips > 0);
            return (
              <div key={r.agent_id} className="paper-use-printer">
                <p className="paper-use-name">
                  {r.name || r.agent_id}
                  {rolls ? <span className="muted"> · {rolls}</span> : null}
                </p>
                {days.length === 0 ? (
                  <p className="muted printer-map-meta">Nothing printed.</p>
                ) : (
                  <table className="paper-use-table">
                    <caption className="printer-map-sr">Paper used by {r.name || r.agent_id}</caption>
                    <thead>
                      <tr>
                        <th scope="col">Date</th>
                        <th scope="col">Slips</th>
                        <th scope="col">Metres</th>
                      </tr>
                    </thead>
                    <tbody>
                      {days.map((d) => (
                        <tr key={d.date}>
                          <th scope="row">{dayLabel(d.date)}</th>
                          <td>{d.slips}</td>
                          <td>{formatMetres(d.metres)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
