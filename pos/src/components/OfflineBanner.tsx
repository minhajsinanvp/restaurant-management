"use client";

import { useOfflineStatus } from "@/lib/offline/useOfflineStatus";

export function OfflineBanner() {
  const { online, queued, syncing, runFlush } = useOfflineStatus();

  if (online && queued === 0 && !syncing) return null;

  return (
    <div
      className="offline-banner"
      role="status"
      style={{
        padding: "0.55rem 1rem",
        background: online ? "#2a6f5f" : "#9a3610",
        color: "#fff",
        display: "flex",
        justifyContent: "space-between",
        gap: "0.75rem",
        alignItems: "center",
        fontSize: "0.9rem",
      }}
    >
      <span>
        {!online
          ? `Offline${queued ? ` · ${queued} queued` : ""}`
          : syncing
            ? `Syncing${queued ? ` · ${queued} left` : "…"}`
            : `${queued} change(s) waiting to sync`}
      </span>
      {online && queued > 0 ? (
        <button
          type="button"
          onClick={() => void runFlush()}
          style={{
            border: "1px solid rgba(255,255,255,0.4)",
            background: "transparent",
            color: "#fff",
            borderRadius: 3,
            padding: "0.25rem 0.55rem",
            fontWeight: 600,
          }}
        >
          Sync now
        </button>
      ) : null}
    </div>
  );
}
