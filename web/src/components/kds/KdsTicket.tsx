"use client";

import type { Order, OrderLine } from "@/lib/kds/types";
import { kdsStatusLabel, nextKdsStatus, recallKdsStatus } from "@/lib/ui/kdsFlow";

/** One kitchen ticket card. Lines only offer forward bumps; managers also get Recall. */
export function KdsTicket({
  order,
  lines,
  isNew,
  isAddon,
  busyLine,
  disabled,
  canRecall,
  bumpLabel,
  onBump,
  onRecall,
}: {
  order: Order;
  lines: OrderLine[];
  isNew: boolean;
  isAddon: (line: OrderLine) => boolean;
  busyLine: string | null;
  disabled: boolean;
  canRecall: boolean;
  bumpLabel: (status: string) => string;
  onBump: (line: OrderLine) => void;
  onRecall: (line: OrderLine) => void;
}) {
  const headingId = `kds-ticket-${order.id}`;
  return (
    <article className={`ticket${isNew ? " is-new" : ""}`} aria-labelledby={headingId}>
      <div className="ticket-head">
        <h2 className="num" id={headingId}>
          {order.number}
        </h2>
        <span className="table">{order.table_label || "—"}</span>
      </div>
      <div className="ticket-sub">
        {isNew ? <span className="kds-badge is-new">New</span> : null}
        {/* A pay-first bill can close before the food is ready; keep the ticket. */}
        <span className="muted">{order.status === "billed" ? "paid" : order.status.replace("_", " ")}</span>
      </div>
      {lines.map((line) => {
        const nxt = nextKdsStatus(line.status);
        const back = canRecall && line.status === "ready" ? recallKdsStatus(line.status) : null;
        const addon = isAddon(line);
        const busy = busyLine === line.id;
        return (
          <div
            key={line.id}
            className={`line${addon ? " is-addon" : ""}${line.status === "pending" ? " is-pending" : ""}`}
          >
            <div className="line-row">
              <span className="qty">
                {addon ? <span className="kds-badge is-addon">Add-on</span> : null}
                {Number(line.quantity)}× {line.name_snapshot}
              </span>
              <span className={`line-status is-${line.status}`}>{kdsStatusLabel(line.status)}</span>
            </div>
            {line.kitchen_note ? <div className="note">{line.kitchen_note}</div> : null}
            {nxt || back ? (
              <div className="line-actions">
                {back ? (
                  <button
                    type="button"
                    className="bump bump-recall"
                    disabled={busy || disabled}
                    onClick={() => onRecall(line)}
                    aria-label={`Recall ${line.name_snapshot} to preparing`}
                  >
                    Recall
                  </button>
                ) : null}
                {nxt ? (
                  <button
                    type="button"
                    className={`bump ${line.status === "ready" ? "bump-ready" : "bump-prep"}`}
                    disabled={busy || disabled}
                    onClick={() => onBump(line)}
                    aria-label={`${bumpLabel(line.status)}: ${Number(line.quantity)}× ${line.name_snapshot}`}
                  >
                    {busy ? "Saving…" : bumpLabel(line.status)}
                  </button>
                ) : null}
              </div>
            ) : null}
          </div>
        );
      })}
    </article>
  );
}
