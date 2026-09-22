"use client";

import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminShell } from "@/components/admin/AdminShell";
import { api, ApiError } from "@/lib/admin/api";
import { useAdminSession } from "@/lib/admin/useAdminSession";
import type { TableRow } from "@/lib/admin/types";

type Reservation = {
  id: string;
  table: string | null;
  table_code: string | null;
  guest_name: string;
  party_size: number;
  starts_at: string;
  notes: string;
  status: string;
  hold_from?: string;
  hold_until?: string;
  capacity_warning?: boolean;
};

function todayLocal() {
  const d = new Date();
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function toLocalInputValue(d: Date) {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function formatWhen(iso: string) {
  try {
    return new Date(iso).toLocaleString();
  } catch {
    return iso;
  }
}

export default function ReservationsPage() {
  const router = useRouter();
  const session = useAdminSession();
  const [tables, setTables] = useState<TableRow[]>([]);
  const [rows, setRows] = useState<Reservation[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [day, setDay] = useState(todayLocal());
  const [guestName, setGuestName] = useState("");
  const [partySize, setPartySize] = useState("2");
  const [startsAt, setStartsAt] = useState(() => {
    const d = new Date();
    d.setMinutes(0, 0, 0);
    d.setHours(d.getHours() + 1);
    return toLocalInputValue(d);
  });
  const [tableId, setTableId] = useState("");
  const [notes, setNotes] = useState("");

  const freeTables = useMemo(
    () => tables.filter((t) => t.status === "free" || t.status === "reserved"),
    [tables],
  );

  const selectedTable = useMemo(
    () => tables.find((t) => t.id === tableId) ?? null,
    [tables, tableId],
  );

  const softCapacityWarn = useMemo(() => {
    if (!selectedTable) return false;
    const party = Number(partySize) || 0;
    return party > selectedTable.capacity;
  }, [selectedTable, partySize]);

  const load = useCallback(async () => {
    try {
      const [tbl, res] = await Promise.all([
        api<TableRow[]>("/tables/"),
        api<Reservation[]>(
          `/tables/reservations/?from=${day}&to=${day}`,
        ),
      ]);
      setTables(tbl);
      setRows(res);
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/admin/login");
        return;
      }
      setError(err instanceof ApiError ? err.message : "Load failed");
    }
  }, [day, router]);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/admin/login");
      return;
    }
    void load();
  }, [load, router, session.ready, session.token]);

  async function onCreate(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      const body: Record<string, unknown> = {
        guest_name: guestName.trim(),
        party_size: Number(partySize) || 2,
        starts_at: new Date(startsAt).toISOString(),
        notes: notes.trim(),
      };
      if (tableId) body.table_id = tableId;
      await api("/tables/reservations/", { method: "POST", body });
      setGuestName("");
      setPartySize("2");
      setNotes("");
      setTableId("");
      setNote("Reservation booked");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Book failed");
    } finally {
      setBusy(false);
    }
  }

  async function setStatus(id: string, status: string) {
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      await api(`/tables/reservations/${id}/status/`, {
        method: "POST",
        body: { status },
      });
      setNote(`Marked ${status.replace("_", " ")}`);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Update failed");
    } finally {
      setBusy(false);
    }
  }

  const booked = rows.filter((r) => r.status === "booked");
  const done = rows.filter((r) => r.status !== "booked");

  return (
    <AdminShell>

      <p className="muted">
        Book guests · hold window ±15 min around start · Seat frees table for POS ·
        party size need not match seats (soft warn only).
      </p>
      {error ? <div className="error">{error}</div> : null}
      {note ? <p className="muted">{note}</p> : null}

      <div className="admin-split">
        <section className="panel">
          <div
            style={{
              display: "flex",
              gap: "0.75rem",
              alignItems: "center",
              flexWrap: "wrap",
              marginBottom: "0.75rem",
            }}
          >
            <h2 style={{ margin: 0 }}>Day</h2>
            <input
              type="date"
              value={day}
              onChange={(e) => setDay(e.target.value)}
              disabled={busy}
            />
          </div>

          <h3>Booked ({booked.length})</h3>
          {booked.length === 0 ? (
            <p className="muted">No open bookings this day</p>
          ) : (
            <ul className="lines">
              {booked.map((r) => (
                <li key={r.id}>
                  <span>
                    <strong>{r.guest_name}</strong>
                    <span className="muted">
                      {" "}
                      · {r.party_size}p · {formatWhen(r.starts_at)}
                      {r.hold_until
                        ? ` · hold until ${formatWhen(r.hold_until)}`
                        : ""}
                      {r.table_code ? ` · ${r.table_code}` : " · no table"}
                      {r.capacity_warning ? " · over capacity" : ""}
                      {r.notes ? ` · ${r.notes}` : ""}
                    </span>
                  </span>
                  <span style={{ display: "flex", gap: "0.35rem", flexWrap: "wrap" }}>
                    <AdminAction
                      type="button"
                      className="btn btn-primary"
                      disabled={busy}
                      onClick={() => void setStatus(r.id, "seated")}
                      icon="check"
                      label={`Seated · ${r.guest_name}`}
                    />
                    <AdminAction
                      type="button"
                      className="btn btn-secondary"
                      disabled={busy}
                      onClick={() => void setStatus(r.id, "cancelled")}
                      icon="close"
                      label={`Cancel · ${r.guest_name}`}
                    />
                    <AdminAction
                      type="button"
                      className="btn btn-ghost"
                      disabled={busy}
                      onClick={() => void setStatus(r.id, "no_show")}
                      icon="block"
                      label={`No-show · ${r.guest_name}`}
                    />
                  </span>
                </li>
              ))}
            </ul>
          )}

          {done.length > 0 ? (
            <>
              <h3>Done ({done.length})</h3>
              <ul className="lines">
                {done.map((r) => (
                  <li key={r.id}>
                    <span>
                      <strong>{r.guest_name}</strong>
                      <span className="muted">
                        {" "}
                        · {r.status} · {formatWhen(r.starts_at)}
                        {r.table_code ? ` · ${r.table_code}` : ""}
                      </span>
                    </span>
                  </li>
                ))}
              </ul>
            </>
          ) : null}
        </section>
        <section className="panel">
          <h2>New booking</h2>
          <form onSubmit={onCreate}>
            <div className="field">
              <label htmlFor="guest">Guest name</label>
              <input
                id="guest"
                value={guestName}
                onChange={(e) => setGuestName(e.target.value)}
                required
                disabled={busy}
              />
            </div>
            <div className="field">
              <label htmlFor="party">Party size</label>
              <input
                id="party"
                inputMode="numeric"
                value={partySize}
                onChange={(e) => setPartySize(e.target.value)}
                required
                disabled={busy}
              />
            </div>
            <div className="field">
              <label htmlFor="when">Starts at</label>
              <input
                id="when"
                type="datetime-local"
                value={startsAt}
                onChange={(e) => setStartsAt(e.target.value)}
                required
                disabled={busy}
              />
            </div>
            <div className="field">
              <label htmlFor="tbl">Table (optional)</label>
              <select
                id="tbl"
                value={tableId}
                onChange={(e) => setTableId(e.target.value)}
                disabled={busy}
              >
                <option value="">Unassigned</option>
                {freeTables.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.display_name || t.code} · {t.capacity} seats · {t.status}
                  </option>
                ))}
              </select>
              {softCapacityWarn ? (
                <p className="muted" style={{ color: "#b8892a", marginTop: "0.35rem" }}>
                  Party ({partySize}) larger than table ({selectedTable?.capacity} seats) —
                  OK to book; host judgment / combine tables.
                </p>
              ) : null}
            </div>
            <div className="field">
              <label htmlFor="rnotes">Notes</label>
              <input
                id="rnotes"
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
                placeholder="Window / birthday…"
                disabled={busy}
              />
            </div>
            <AdminAction
              type="submit"
              className="btn btn-primary"
              disabled={busy}
              icon="calendar"
              label="Book"
            />
          </form>
        </section>
      </div>


    </AdminShell>
  );
}
