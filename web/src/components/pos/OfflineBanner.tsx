"use client";

import { useState, type CSSProperties } from "react";

import { ConfirmSheet } from "@/components/pos/ConfirmSheet";
import type { OutboxRow } from "@/lib/pos/offline/db";
import { isMoneyJob } from "@/lib/pos/offline/outbox";
import { useOfflineStatus } from "@/lib/pos/offline/useOfflineStatus";

function kindLabel(kind: string) {
  switch (kind) {
    case "order.create":
      return "Open ticket";
    case "order.add_line":
      return "Add item";
    case "order.send_kitchen":
      return "Send kitchen";
    case "order.bill":
      return "Open bill";
    case "billing.pay":
      return "Payment";
    case "billing.close":
      return "Close bill";
    default:
      return kind;
  }
}

export function OfflineBanner() {
  const {
    online,
    queued,
    othersQueued,
    syncing,
    jobs,
    runFlush,
    retryJob,
    dismissJob,
    retryFailed,
  } = useOfflineStatus();
  const [open, setOpen] = useState(false);
  const [dismissTarget, setDismissTarget] = useState<OutboxRow | null>(null);

  if (online && queued === 0 && !syncing && othersQueued === 0) return null;

  const errors = jobs.filter((j) => j.status === "error").length;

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
                ? `${errors} sync error(s) · ${queued} queued`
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
            >
              {open ? "Hide" : "Queue"}
            </button>
          ) : null}
          {online && queued > 0 ? (
            <button type="button" onClick={() => void runFlush()} style={btnStyle}>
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
                Retry failed
              </button>
            </li>
          ) : null}
          {jobs.map((job) => (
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
                <strong>{kindLabel(job.kind)}</strong>
                <span style={{ opacity: 0.85 }}>
                  {" "}
                  · {job.status}
                  {job.last_error ? ` — ${job.last_error}` : ""}
                </span>
              </span>
              <span style={{ display: "flex", gap: "0.25rem", flexShrink: 0 }}>
                {job.status === "error" && job.id ? (
                  <>
                    <button
                      type="button"
                      disabled={!online}
                      onClick={() => void retryJob(job.id!)}
                      style={btnStyle}
                    >
                      Retry
                    </button>
                    <button
                      type="button"
                      onClick={() => setDismissTarget(job)}
                      style={btnStyle}
                    >
                      Dismiss
                    </button>
                  </>
                ) : null}
              </span>
            </li>
          ))}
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
  fontWeight: 600,
  fontSize: "0.85rem",
};
