"use client";

import { useEffect } from "react";

export type AttendanceToastState = { id: number; text: string; tone: "ok" | "error" };

const OK_MS = 6000;

/**
 * Bottom toast for Admin → Attendance devices. Success toasts fade after a few seconds;
 * errors stay until closed or replaced (they may carry a support Ref).
 */
export function AttendanceToast({
  toast,
  onClose,
}: {
  toast: AttendanceToastState | null;
  onClose: () => void;
}) {
  useEffect(() => {
    if (!toast || toast.tone === "error") return;
    const timer = window.setTimeout(onClose, OK_MS);
    return () => window.clearTimeout(timer);
  }, [toast, onClose]);

  return (
    <div className="att-toast-region" aria-live="polite" role="status">
      {toast ? (
        <div className="att-toast" data-tone={toast.tone} key={toast.id}>
          <span>{toast.text}</span>
          <button type="button" onClick={onClose} aria-label="Dismiss message">
            ×
          </button>
        </div>
      ) : null}
    </div>
  );
}
