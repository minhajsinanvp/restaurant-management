"use client";

import { FormEvent, useState } from "react";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminDrawer } from "@/components/admin/AdminDrawer";
import { ApiError } from "@/lib/admin/api";
import {
  addShift,
  editShift,
  entryLine,
  outIsNextDay,
  reasonProblem,
  removeShift,
  shortDate,
  timesProblem,
} from "@/lib/attendanceFix";
import { shopNowHHMM, type DayEntry, type StaffOption } from "@/lib/attendanceReport";

/** What the drawer is doing: add a shift, change one's times, or remove one. */
export type FixTarget =
  | { mode: "add"; date: string; userId?: string }
  | { mode: "edit" | "remove"; date: string; userId: string; userName: string; entry: DayEntry };

/**
 * Add / change / remove a person's shift (staff-shifts.md § Owner / manager). Times are the shop's
 * clock; an out earlier than the in is the next day; a reason is always asked and kept in the
 * audit log. Removing only hides the shift (it can be put back), so there is no second confirm.
 */
export function ShiftFixDrawer({
  open,
  target,
  staffOptions,
  today,
  canWrite,
  onClose,
  onSaved,
}: {
  open: boolean;
  target: FixTarget;
  staffOptions: StaffOption[];
  /** Shop today, "YYYY-MM-DD". */
  today: string;
  canWrite: boolean;
  onClose: () => void;
  onSaved: (message: string) => void;
}) {
  // Remounted per open (key in the parent), so initial state comes straight from props.
  const entry = target.mode === "add" ? null : target.entry;
  const [userId, setUserId] = useState(target.userId ?? "");
  const [date, setDate] = useState(target.date);
  const [inTime, setInTime] = useState(entry?.in ?? "");
  const [outTime, setOutTime] = useState(entry && !entry.missed_out ? entry.out ?? "" : "");
  const [stillIn, setStillIn] = useState(!!entry?.open);
  const [reason, setReason] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const removing = target.mode === "remove";
  const name = target.mode === "add" ? staffOptions.find((s) => s.id === userId)?.username ?? "" : target.userName;
  const title =
    target.mode === "add" ? "Add attendance" : removing ? `Remove ${name}’s shift` : `Change ${name}’s times`;
  const canStillIn = date === today;
  const nextDay = !stillIn && outIsNextDay(inTime, outTime);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    const times = { date, in_time: inTime, out_time: stillIn && canStillIn ? "" : outTime, stillIn: stillIn && canStillIn };
    const found =
      (target.mode === "add" && !userId ? "Pick a staff member." : null) ??
      (removing ? null : timesProblem(times, today, shopNowHHMM())) ??
      reasonProblem(reason);
    setProblem(found);
    if (found) return;
    setBusy(true);
    try {
      const body = { date, in_time: inTime, out_time: times.stillIn ? null : outTime, reason: reason.trim() };
      if (target.mode === "add") {
        await addShift({ ...body, user: userId });
        onSaved(`Added ${name}’s shift on ${shortDate(date)}.`);
      } else if (target.mode === "edit") {
        await editShift(target.entry.id, body);
        onSaved(`Changed ${name}’s times on ${shortDate(date)}.`);
      } else {
        await removeShift(target.entry.id, reason.trim());
        onSaved(`Removed ${name}’s shift on ${shortDate(target.date)}. You can put it back below the table.`);
      }
    } catch (err) {
      setProblem(err instanceof ApiError ? err.message : "Could not save. Try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <AdminDrawer open={open} title={title} onClose={onClose}>
      <form onSubmit={onSubmit} noValidate className="att-fix-form">
        {entry ? (
          <p className="muted">
            {shortDate(target.date)} · {entryLine(entry)}
          </p>
        ) : null}

        {target.mode === "add" ? (
          <div className="field">
            <label htmlFor="att-fix-staff">Staff</label>
            <select id="att-fix-staff" value={userId} onChange={(e) => setUserId(e.target.value)}>
              <option value="">Pick a person</option>
              {staffOptions.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.username}
                </option>
              ))}
            </select>
          </div>
        ) : null}

        {!removing ? (
          <>
            <div className="field">
              <label htmlFor="att-fix-date">Date (day of the in time)</label>
              <input
                id="att-fix-date"
                type="date"
                className="att-input"
                value={date}
                max={today}
                onChange={(e) => setDate(e.target.value)}
              />
            </div>
            <div className="att-fix-times">
              <div className="field">
                <label htmlFor="att-fix-in">In</label>
                <input
                  id="att-fix-in"
                  type="time"
                  className="att-input att-time"
                  value={inTime}
                  onChange={(e) => setInTime(e.target.value)}
                />
              </div>
              <div className="field">
                <label htmlFor="att-fix-out">Out</label>
                <input
                  id="att-fix-out"
                  type="time"
                  className="att-input att-time"
                  value={stillIn && canStillIn ? "" : outTime}
                  disabled={stillIn && canStillIn}
                  onChange={(e) => setOutTime(e.target.value)}
                  aria-describedby="att-fix-out-help"
                />
              </div>
            </div>
            <p id="att-fix-out-help" className="att-hint">
              {nextDay ? "Out is the next day (a night shift)." : "An out time earlier than the in time counts as the next day."}
            </p>
            {canStillIn ? (
              <label className="att-check">
                <input type="checkbox" checked={stillIn} onChange={(e) => setStillIn(e.target.checked)} />
                <span>Still in (no out time yet)</span>
              </label>
            ) : null}
          </>
        ) : (
          <p className="att-hint">
            The shift stops counting in hours and the CSV. It is kept, and you can put it back from “Removed on
            this day” under the table.
          </p>
        )}

        <div className="field">
          <label htmlFor="att-fix-reason">Reason</label>
          <input
            id="att-fix-reason"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder={removing ? "Tapped twice by mistake" : "Machine was off"}
            maxLength={255}
            autoComplete="off"
          />
          <span className="muted">Saved in the audit log with your name.</span>
        </div>

        {problem ? (
          <div className="error" role="alert">
            {problem}
          </div>
        ) : null}

        <div className="att-actions">
          <AdminAction
            type="submit"
            className={removing ? "btn btn-danger" : "btn btn-primary"}
            icon={removing ? "trash" : target.mode === "add" ? "plus" : "save"}
            label={busy ? "Saving…" : removing ? "Remove shift" : target.mode === "add" ? "Add attendance" : "Save times"}
            showLabel
            disabled={busy || !canWrite}
          />
          <AdminAction className="btn btn-ghost" icon="close" label="Cancel" showLabel disabled={busy} onClick={onClose} />
        </div>
        {!canWrite ? (
          <p className="muted" role="status">
            You&rsquo;re offline. Connect to save.
          </p>
        ) : null}
      </form>
    </AdminDrawer>
  );
}
