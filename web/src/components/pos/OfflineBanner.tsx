"use client";

import { useState, type CSSProperties } from "react";

import { ConfirmSheet } from "@/components/pos/ConfirmSheet";
import type { OutboxRow } from "@/lib/pos/offline/db";
import { isMoneyJob } from "@/lib/pos/offline/outbox";
import { useOfflineStatus } from "@/lib/pos/offline/useOfflineStatus";

/** A pending job that failed this many times can be dismissed from the queue. */
const DISMISS_AFTER_ATTEMPTS = 3;

function kindLabel(kind: string) {
  switch (kind) {
    case "order.create":
      return "Open ticket";
    case "order.add_line":
      return "Add item";
    case "order.set_line_quantity":
      return "Change quantity";
    case "order.line_note":
      return "Kitchen note";
    case "order.parcel":
      return "Parcel (packing)";
    case "order.send_kitchen":
      return "Send kitchen";
    case "order.void_line":
      return "Remove item";
    case "order.cancel":
      return "Cancel order";
    case "order.bill":
      return "Open bill";
    case "billing.pay":
      return "Payment";
    case "billing.close":
      return "Close bill";
    case "order.quick_sale":
      return "Quick bill";
    case "billing.settle":
      return "Pay & close bill";
    case "billing.pricing":
      return "Bill discount";
    case "expense.create":
      return "Expense";
    default:
      return kind;
  }
}

function waitText(ms: number): string {
  const s = Math.max(1, Math.round(ms / 1000));
  return s < 60 ? `${s} s` : `${Math.round(s / 60)} min`;
}

function jobState(job: OutboxRow, waitingOn: OutboxRow | undefined, now: number): string {
  if (job.status === "error") return "needs attention";
  if (job.status === "syncing") return "sending…";
  if (waitingOn) return `waiting for “${kindLabel(waitingOn.kind)}” to sync first`;
  if (job.next_attempt_at && job.next_attempt_at > now) {
    return `retrying in ~${waitText(job.next_attempt_at - now)}`;
  }
  if (job.attempts) return "retrying";
  return "queued";
}

export function OfflineBanner() {
  const {
    online,
    queued,
    othersQueued,
    syncing,
    jobs,
    waiting,
    runFlush,
    retryJob,
    dismissJob,
    retryFailed,
  } = useOfflineStatus();
  const [open, setOpen] = useState(false);
  const [dismissTarget, setDismissTarget] = useState<OutboxRow | null>(null);

  if (online && queued === 0 && !syncing && othersQueued === 0) return null;

  const errors = jobs.filter((j) => j.status === "error").length;
  const byId = new Map<number, OutboxRow>();
  for (const j of jobs) if (j.id) byId.set(j.id, j);
  const now = Date.now();
  const dependents = (id: number | undefined) =>
    id === undefined ? 0 : [...waiting.values()].filter((v) => v === id).length;

  return (
    <div
      className="offline-banner"
      role="status"
      style={{
        background: online ? (errors ? "#8a5a12" : "#2a6f5f") : "#9a3610",
        color: "#fff",
        fontSize: "0.9rem",
      }}
    >
      <div
        style={{
          padding: "0.55rem 1rem",
          display: "flex",
          justifyContent: "space-between",
          gap: "0.75rem",
          alignItems: "center",
        }}
      >
        <span>
          {!online
            ? `Offline${queued ? ` · ${queued} queued` : ""}`
            : syncing
              ? `Syncing${queued ? ` · ${queued} left` : "…"}`
              : errors
                ? `${errors} change(s) need attention · ${queued} queued`
                : queued
                  ? `${queued} change(s) waiting to sync`
                  : ""}
          {othersQueued > 0
            ? `${queued || !online || syncing ? " · " : ""}${othersQueued} unsynced change(s) from another staff login on this device — they sync when that person signs in again`
            : ""}
        </span>
        <span style={{ display: "flex", gap: "0.35rem", flexShrink: 0 }}>
          {queued > 0 ? (
            <button
              type="button"
              onClick={() => setOpen((v) => !v)}
              style={btnStyle}
              aria-expanded={open}
            >
              {open ? "Hide" : "Queue"}
            </button>
          ) : null}
          {online && queued > 0 ? (
            <button type="button" onClick={() => void runFlush(true)} style={btnStyle}>
              Sync now
            </button>
          ) : null}
        </span>
      </div>
      {open && jobs.length > 0 ? (
        <ul
          style={{
            margin: 0,
            padding: "0 1rem 0.65rem",
            listStyle: "none",
            borderTop: "1px solid rgba(255,255,255,0.2)",
          }}
        >
          {errors > 0 ? (
            <li style={{ padding: "0.4rem 0", display: "flex", gap: "0.5rem" }}>
              <button
                type="button"
                onClick={() => void retryFailed()}
                style={btnStyle}
                disabled={!online}
              >
                Retry all that need attention
              </button>
            </li>
          ) : null}
          {jobs.map((job) => {
            const label = kindLabel(job.kind);
            const blockerId = job.id ? waiting.get(job.id) : undefined;
            const blocker = blockerId !== undefined ? byId.get(blockerId) : undefined;
            const retrying = job.status === "pending" && (job.attempts ?? 0) > 0;
            const canRetry = job.status === "error" || (retrying && !blocker);
            const canDismiss =
              job.status === "error" ||
              (retrying && (job.attempts ?? 0) >= DISMISS_AFTER_ATTEMPTS);
            return (
              <li
                key={job.id}
                style={{
                  padding: "0.4rem 0",
                  borderTop: "1px solid rgba(255,255,255,0.12)",
                  display: "flex",
                  justifyContent: "space-between",
                  gap: "0.5rem",
                  alignItems: "flex-start",
                }}
              >
                <span style={{ minWidth: 0 }}>
                  <strong>{label}</strong>
                  <span style={{ opacity: 0.85 }}> · {jobState(job, blocker, now)}</span>
                  {job.last_error ? (
                    <span style={{ display: "block" }}>{job.last_error}</span>
                  ) : null}
                  {job.error_hint && job.status !== "syncing" ? (
                    <span style={{ display: "block", opacity: 0.85, fontSize: "0.82rem" }}>
                      {job.error_hint}
                    </span>
                  ) : null}
                </span>
                <span style={{ display: "flex", gap: "0.25rem", flexShrink: 0 }}>
                  {canRetry && job.id ? (
                    <button
                      type="button"
                      disabled={!online}
                      onClick={() => void retryJob(job.id!)}
                      style={btnStyle}
                      aria-label={`Retry ${label}`}
                    >
                      {job.status === "error" ? "Retry" : "Retry now"}
                    </button>
                  ) : null}
                  {canDismiss && job.id ? (
                    <button
                      type="button"
                      onClick={() => setDismissTarget(job)}
                      style={btnStyle}
                      aria-label={`Dismiss ${label}`}
                    >
                      Dismiss
                    </button>
                  ) : null}
                </span>
              </li>
            );
          })}
        </ul>
      ) : null}
      {dismissTarget ? (
        <ConfirmSheet
          title={
            isMoneyJob(dismissTarget.kind)
              ? `Discard this ${kindLabel(dismissTarget.kind).toLowerCase()}?`
              : "Discard this change?"
          }
          confirmLabel={
            isMoneyJob(dismissTarget.kind) ? "Discard — not recorded" : "Discard change"
          }
          cancelLabel="Keep in queue"
          danger
          onCancel={() => setDismissTarget(null)}
          onConfirm={() => {
            const id = dismissTarget.id;
            setDismissTarget(null);
            if (id) void dismissJob(id);
          }}
        >
          {isMoneyJob(dismissTarget.kind) ? (
            <p style={{ margin: 0 }}>
              This {kindLabel(dismissTarget.kind).toLowerCase()} has{" "}
              <strong>not been saved to MeelMate</strong>. If you discard it, the
              bill stays unpaid/open on the server and you must redo it by hand.
              Only discard if you are sure it was already recorded another way.
            </p>
          ) : (
            <p style={{ margin: 0 }}>
              &ldquo;{kindLabel(dismissTarget.kind)}&rdquo; has not been saved to
              MeelMate. Discarding removes it from this device permanently.
            </p>
          )}
          {dismissTarget.kind === "order.bill" ? (
            <p style={{ marginBottom: 0 }}>
              Payments or a close queued for this offline bill will fail too: dismiss them
              and take payment again on the ticket.
            </p>
          ) : dependents(dismissTarget.id) > 0 ? (
            <p style={{ marginBottom: 0 }}>
              {dependents(dismissTarget.id)} later change(s) on this ticket are waiting for
              this one and will be sent after you discard it.
            </p>
          ) : null}
          {dismissTarget.last_error ? (
            <p className="muted" style={{ marginBottom: 0 }}>
              Last error: {dismissTarget.last_error}
            </p>
          ) : null}
        </ConfirmSheet>
      ) : null}
    </div>
  );
}

const btnStyle: CSSProperties = {
  border: "1px solid rgba(255,255,255,0.4)",
  background: "transparent",
  color: "#fff",
  borderRadius: 3,
  padding: "0.25rem 0.55rem",
  minHeight: 36,
  fontWeight: 600,
  fontSize: "0.85rem",
};
