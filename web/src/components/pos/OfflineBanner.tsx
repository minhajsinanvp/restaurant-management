"use client";

import { useState, type CSSProperties } from "react";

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
    syncing,
    jobs,
    runFlush,
    retryJob,
    dismissJob,
    retryFailed,
  } = useOfflineStatus();
  const [open, setOpen] = useState(false);

  if (online && queued === 0 && !syncing) return null;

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
                : `${queued} change(s) waiting to sync`}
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
                      onClick={() => void dismissJob(job.id!)}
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
