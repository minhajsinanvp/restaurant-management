"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { AdminListSkeleton } from "@/components/admin/AdminListSkeleton";
import { ApiError } from "@/lib/admin/api";
import {
  approveRequest,
  fetchRequests,
  REQUEST_FILTERS,
  rejectRequest,
  requestKindLabel,
  requestSpanText,
  requestStatusLabel,
  type AttendanceRequestRow,
  type RequestFilter,
} from "@/lib/attendanceFix";
import { formatDateTime } from "@/lib/datetime";
import { useOnline } from "@/lib/ui/useOnline";

import { AttendanceToast, type AttendanceToastState } from "./AttendanceToast";

import "@/styles/attendance.css";

const STATUS_TONE: Record<AttendanceRequestRow["status"], string> = {
  waiting: "warn",
  approved: "ok",
  rejected: "bad",
  cancelled: "muted",
};

/**
 * Attendance → Requests (staff-shifts.md § Owner / manager): what staff asked from the phone app —
 * add a missed shift or remove a wrong one. Approve makes or hides the shift (times are checked
 * again; a clash says why), Turn down keeps attendance as it is. A note is optional.
 */
export function AttendanceRequestsView({
  enabled,
  onWaitingChange,
}: {
  enabled: boolean;
  /** The waiting count after each load (the tab badge). */
  onWaitingChange?: (waiting: number) => void;
}) {
  const online = useOnline();
  const [filter, setFilter] = useState<RequestFilter>("waiting");
  const [rows, setRows] = useState<AttendanceRequestRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [toast, setToast] = useState<AttendanceToastState | null>(null);
  const generation = useRef(0);
  const waitingChange = useRef(onWaitingChange);
  waitingChange.current = onWaitingChange;

  const load = useCallback(async () => {
    generation.current += 1;
    const gen = generation.current;
    setLoading(true);
    try {
      const { rows: next, waiting } = await fetchRequests(filter);
      if (gen !== generation.current) return;
      setRows(next);
      setError(null);
      waitingChange.current?.(waiting);
    } catch (err) {
      if (gen !== generation.current) return;
      setError(err instanceof ApiError ? err.message : "Could not load requests");
    } finally {
      if (gen === generation.current) setLoading(false);
    }
  }, [filter]);

  useEffect(() => {
    if (!enabled) return;
    void load();
  }, [enabled, load]);

  const closeToast = useCallback(() => setToast(null), []);

  async function decide(row: AttendanceRequestRow, approve: boolean) {
    setBusy(row.id);
    try {
      const note = (notes[row.id] ?? "").trim();
      await (approve ? approveRequest(row.id, note) : rejectRequest(row.id, note));
      const what = row.kind === "add" ? "added" : "removed";
      setToast({
        id: Date.now(),
        tone: "ok",
        text: approve
          ? `Approved. ${row.username}’s shift on ${requestSpanText(row)} is ${what}.`
          : `Turned down ${row.username}’s request. Attendance stays as it was.`,
      });
      void load();
    } catch (err) {
      setToast({ id: Date.now(), tone: "error", text: err instanceof ApiError ? err.message : "Could not save. Try again." });
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="att-page att-report">
      <section className="panel" aria-labelledby="att-req-head">
        <div className="admin-panel-head">
          <h2 id="att-req-head">Requests from staff</h2>
          <AdminAction
            className="btn btn-ghost"
            icon="refresh"
            label={loading ? "Loading…" : "Refresh"}
            disabled={!online || loading}
            onClick={() => void load()}
          />
          <p className="muted">
            Staff ask from the MeelMate phone app (Account → Attendance) to add a shift they missed or remove a wrong
            one. Nothing changes until you approve.
          </p>
        </div>

        <div className="att-request-filters" role="group" aria-label="Show requests">
          {REQUEST_FILTERS.map((f) => (
            <button
              key={f.id}
              type="button"
              className="btn btn-ghost btn-sm"
              aria-pressed={filter === f.id}
              onClick={() => setFilter(f.id)}
            >
              {f.label}
            </button>
          ))}
        </div>

        {error ? (
          <div className="error" role="alert">
            {error}
          </div>
        ) : null}

        {rows === null ? (
          error ? null : <AdminListSkeleton label="Loading requests…" />
        ) : rows.length === 0 ? (
          <AdminEmptyState
            icon="check"
            title={filter === "waiting" ? "No requests waiting" : "No requests here"}
            description="When someone asks from the phone app, the request shows here for you to approve or turn down."
          />
        ) : (
          <ul className="att-request-list" aria-busy={loading || undefined}>
            {rows.map((r) => {
              const noteId = `att-req-note-${r.id}`;
              return (
                <li key={r.id} className="att-request">
                  <div>
                    <div className="att-request-who">
                      <strong>{r.username}</strong>
                      <span className="att-badge" data-tone={r.kind === "add" ? "info" : "bad"}>
                        {requestKindLabel(r.kind)}
                      </span>
                      {r.status !== "waiting" ? (
                        <span className="att-badge" data-tone={STATUS_TONE[r.status]}>
                          {requestStatusLabel(r.status)}
                        </span>
                      ) : null}
                    </div>
                    <div className="att-request-when">{requestSpanText(r)}</div>
                    <p className="att-request-reason">“{r.reason}”</p>
                    <span className="att-sub">
                      Asked {formatDateTime(r.created_at)}
                      {r.decided_by_name ? ` · ${requestStatusLabel(r.status)} by ${r.decided_by_name}` : ""}
                      {r.decision_note ? ` · “${r.decision_note}”` : ""}
                    </span>
                  </div>
                  {r.status === "waiting" ? (
                    <div className="att-request-side">
                      <label className="att-sr" htmlFor={noteId}>
                        Note for {r.username} (optional)
                      </label>
                      <input
                        id={noteId}
                        className="att-input att-request-note"
                        placeholder="Note (optional)"
                        maxLength={255}
                        value={notes[r.id] ?? ""}
                        onChange={(e) => setNotes((n) => ({ ...n, [r.id]: e.target.value }))}
                      />
                      <div className="att-actions">
                        <button
                          type="button"
                          className="btn btn-primary btn-sm"
                          disabled={!online || busy === r.id}
                          onClick={() => void decide(r, true)}
                        >
                          {busy === r.id ? "Saving…" : "Approve"}
                        </button>
                        <button
                          type="button"
                          className="btn btn-ghost btn-sm"
                          disabled={!online || busy === r.id}
                          onClick={() => void decide(r, false)}
                        >
                          Turn down
                        </button>
                      </div>
                    </div>
                  ) : null}
                </li>
              );
            })}
          </ul>
        )}
      </section>
      <AttendanceToast toast={toast} onClose={closeToast} />
    </div>
  );
}
