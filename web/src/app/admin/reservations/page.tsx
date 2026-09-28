"use client";

import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminDrawer } from "@/components/admin/AdminDrawer";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { AdminIcon } from "@/components/admin/AdminIcon";
import { AdminShell } from "@/components/admin/AdminShell";
import { AdminTabs } from "@/components/admin/AdminTabs";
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
    return new Date(iso).toLocaleString(undefined, {
      weekday: "short",
      hour: "numeric",
      minute: "2-digit",
    });
  } catch {
    return iso;
  }
}

function formatHold(iso: string) {
  try {
    return new Date(iso).toLocaleTimeString(undefined, {
      hour: "numeric",
      minute: "2-digit",
    });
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
  const [formOpen, setFormOpen] = useState(false);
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
  const [listTab, setListTab] = useState<"booked" | "done">("booked");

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
      setFormOpen(false);
      setNote("Reservation booked");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Book failed");
    } finally {
      setBusy(false);
    }
  }

  function openAdd() {
    setFormOpen(true);
  }

  function closeForm() {
    setFormOpen(false);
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

      <section className="panel">
          <div className="admin-filter-bar">
            <h2>Day</h2>
            <label className="admin-date-control">
              <AdminIcon name="calendar" />
              <input
                type="date"
                value={day}
                onChange={(e) => setDay(e.target.value)}
                disabled={busy}
                aria-label="Reservation day"
              />
            </label>
          </div>

          <div className="admin-panel-head">
            <h3>Bookings</h3>
            <AdminAction
              type="button"
              className="btn btn-primary"
              icon="plus"
              label="Add reservation"
              showLabel
              disabled={busy}
              onClick={openAdd}
            />
          </div>
          <AdminTabs
            label="Reservation lists"
            value={listTab}
            onChange={setListTab}
            tabs={[
              { id: "booked", label: "Booked", count: booked.length },
              { id: "done", label: "Done", count: done.length },
            ]}
          />

          {listTab === "booked" ? (
            booked.length === 0 ? (
              <AdminEmptyState
                icon="calendar"
                title="No open bookings"
                description="Nothing booked for this day yet."
                actionLabel="Add reservation"
                onAction={openAdd}
              />
            ) : (
              <div className="admin-card-grid admin-reservation-grid" role="list" aria-label="Booked reservations">
                {booked.map((r) => (
                  <article
                    key={r.id}
                    className="admin-entity-card"
                    data-status={r.capacity_warning ? "occupied" : "reserved"}
                    role="listitem"
                  >
                    <div className="admin-entity-card-top">
                      <span className="admin-entity-card-icon" aria-hidden="true">
                        <AdminIcon name="calendar" />
                      </span>
                      <span className="admin-status" data-status="reserved">
                        booked
                      </span>
                    </div>
                    <div className="admin-entity-card-body">
                      <strong className="admin-entity-card-title">{r.guest_name}</strong>
                      <span className="admin-entity-card-subtitle">
                        {r.party_size} guests · {formatWhen(r.starts_at)}
                      </span>
                      <span className="admin-entity-card-meta">
                        {r.table_code ? `Table ${r.table_code}` : "No table assigned"}
                        {r.hold_until ? ` · hold until ${formatHold(r.hold_until)}` : ""}
                      </span>
                      {r.capacity_warning ? (
                        <span className="admin-entity-card-note">Over capacity</span>
                      ) : null}
                      {r.notes ? <span className="admin-entity-card-meta">{r.notes}</span> : null}
                    </div>
                    <div className="admin-entity-card-actions">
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
                    </div>
                  </article>
                ))}
              </div>
            )
          ) : done.length === 0 ? (
            <AdminEmptyState
              icon="check"
              title="No completed bookings"
              description="Seated, cancelled, and no-show bookings for this day show up here."
            />
          ) : (
            <div className="admin-card-grid admin-reservation-grid" role="list" aria-label="Completed reservations">
              {done.map((r) => (
                <article
                  key={r.id}
                  className="admin-entity-card"
                  data-status={r.status === "cancelled" || r.status === "no_show" ? "off" : "active"}
                  role="listitem"
                >
                  <div className="admin-entity-card-top">
                    <span className="admin-entity-card-icon" aria-hidden="true">
                      {r.guest_name.slice(0, 1).toUpperCase()}
                    </span>
                    <span
                      className="admin-status"
                      data-status={r.status === "seated" ? "occupied" : r.status === "cancelled" || r.status === "no_show" ? "off" : "active"}
                    >
                      {r.status.replace("_", " ")}
                    </span>
                  </div>
                  <div className="admin-entity-card-body">
                    <strong className="admin-entity-card-title">{r.guest_name}</strong>
                    <span className="admin-entity-card-subtitle">{formatWhen(r.starts_at)}</span>
                    <span className="admin-entity-card-meta">
                      {r.party_size} guests
                      {r.table_code ? ` · Table ${r.table_code}` : ""}
                    </span>
                  </div>
                </article>
              ))}
            </div>
          )}
        </section>

      <AdminDrawer open={formOpen} title="Add reservation" onClose={closeForm}>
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
              <div className="admin-date-control">
                <AdminIcon name="calendar" />
                <input
                  id="when"
                  type="datetime-local"
                  value={startsAt}
                  onChange={(e) => setStartsAt(e.target.value)}
                  required
                  disabled={busy}
                />
              </div>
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
            <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
              <AdminAction
                type="submit"
                className="btn btn-primary"
                disabled={busy}
                icon="calendar"
                label="Add reservation"
                showLabel
              />
              <AdminAction
                type="button"
                className="btn btn-ghost"
                disabled={busy}
                onClick={closeForm}
                icon="close"
                label="Cancel"
                showLabel
              />
            </div>
          </form>
      </AdminDrawer>

    </AdminShell>
  );
}
