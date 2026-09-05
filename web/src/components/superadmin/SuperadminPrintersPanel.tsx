"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { superadminFetch } from "@/lib/superadmin-api";

type PrinterRow = {
  id: string;
  name: string;
  host: string | null;
  port: number;
  connection: string;
  purpose?: string;
  online: boolean;
  last_error: string;
};

type StationRow = {
  id: string;
  name: string;
  sort_order: number;
  printer: string | null;
  printer_name: string | null;
};

const emptyPrinter = {
  name: "",
  host: "",
  port: "9100",
  connection: "LAN",
  purpose: "CASHIER",
};
const emptyStation = { name: "", printer: "", sort_order: "0" };

export function SuperadminPrintersPanel({
  restaurantId,
  editMode,
  onChanged,
}: {
  restaurantId: string;
  editMode: boolean;
  onChanged?: () => void;
}) {
  const [printers, setPrinters] = useState<PrinterRow[]>([]);
  const [stations, setStations] = useState<StationRow[]>([]);
  const [printerForm, setPrinterForm] = useState(emptyPrinter);
  const [stationForm, setStationForm] = useState(emptyStation);
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    const [p, s] = await Promise.all([
      superadminFetch<PrinterRow[]>(`/superadmin/restaurants/${restaurantId}/printers/`),
      superadminFetch<StationRow[]>(
        `/superadmin/restaurants/${restaurantId}/kitchen-stations/`,
      ),
    ]);
    setPrinters(p);
    setStations(s);
  }, [restaurantId]);

  useEffect(() => {
    load().catch(() => {
      setPrinters([]);
      setStations([]);
    });
  }, [load]);

  async function addPrinter(e: FormEvent) {
    e.preventDefault();
    if (!editMode) return;
    setBusy(true);
    setError("");
    setMsg("");
    try {
      await superadminFetch(`/superadmin/restaurants/${restaurantId}/printers/`, {
        method: "POST",
        body: JSON.stringify({
          name: printerForm.name,
          host: printerForm.host || null,
          port: Number(printerForm.port),
          connection: printerForm.connection,
          purpose: printerForm.purpose,
        }),
      });
      setPrinterForm(emptyPrinter);
      setMsg("Printer added.");
      await load();
      onChanged?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not add printer");
    } finally {
      setBusy(false);
    }
  }

  async function addStation(e: FormEvent) {
    e.preventDefault();
    if (!editMode) return;
    setBusy(true);
    setError("");
    setMsg("");
    try {
      await superadminFetch(`/superadmin/restaurants/${restaurantId}/kitchen-stations/`, {
        method: "POST",
        body: JSON.stringify({
          name: stationForm.name,
          sort_order: Number(stationForm.sort_order) || 0,
          printer: stationForm.printer || null,
        }),
      });
      setStationForm(emptyStation);
      setMsg("Station added.");
      await load();
      onChanged?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not add station");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="iv-section">
      <div className="iv-section-head">
        <span className="iv-section-title">Printers &amp; stations</span>
        <span className="iv-section-count">{printers.length} printers</span>
      </div>
      <p className="iv-card-sub" style={{ padding: "0 16px 8px" }}>
        Shop admin cannot edit these. Enable Actions to add printers and kitchen stations.
      </p>

      <div className="iv-table-wrap" style={{ marginBottom: 16 }}>
        <table className="iv-table">
          <thead>
            <tr>
              <th>Name</th>
              <th>Purpose</th>
              <th>Host</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {printers.map((p) => (
              <tr key={p.id}>
                <td className="iv-td-strong">{p.name}</td>
                <td>{p.purpose || "ANY"}</td>
                <td className="iv-mono">
                  {p.host || "—"}:{p.port}
                </td>
                <td>
                  <span className={p.online ? "iv-status iv-status-paid" : "iv-status iv-status-off"}>
                    {p.online ? "Online" : "Offline"}
                  </span>
                </td>
              </tr>
            ))}
            {printers.length === 0 ? (
              <tr>
                <td colSpan={4}>No printers yet.</td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </div>

      <div className="iv-table-wrap" style={{ marginBottom: 16 }}>
        <table className="iv-table">
          <thead>
            <tr>
              <th>Station</th>
              <th>Printer</th>
              <th>Order</th>
            </tr>
          </thead>
          <tbody>
            {stations.map((s) => (
              <tr key={s.id}>
                <td className="iv-td-strong">{s.name}</td>
                <td>{s.printer_name || "—"}</td>
                <td>{s.sort_order}</td>
              </tr>
            ))}
            {stations.length === 0 ? (
              <tr>
                <td colSpan={3}>No kitchen stations yet.</td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </div>

      {editMode ? (
        <div className="iv-tech-grid" style={{ padding: "0 16px 16px" }}>
          <form className="iv-tech-field" onSubmit={addPrinter}>
            <span>Add printer</span>
            <input
              value={printerForm.name}
              onChange={(e) => setPrinterForm({ ...printerForm, name: e.target.value })}
              placeholder="Name"
              required
            />
            <select
              value={printerForm.purpose}
              onChange={(e) => setPrinterForm({ ...printerForm, purpose: e.target.value })}
            >
              <option value="CASHIER">Cashier</option>
              <option value="KITCHEN">Kitchen</option>
              <option value="ANY">Any</option>
            </select>
            <input
              value={printerForm.host}
              onChange={(e) => setPrinterForm({ ...printerForm, host: e.target.value })}
              placeholder="Host IP"
            />
            <input
              value={printerForm.port}
              onChange={(e) => setPrinterForm({ ...printerForm, port: e.target.value })}
              placeholder="Port"
              inputMode="numeric"
              required
            />
            <button type="submit" className="iv-btn iv-btn-ghost" disabled={busy}>
              Add printer
            </button>
          </form>

          <form className="iv-tech-field" onSubmit={addStation}>
            <span>Add kitchen station</span>
            <input
              value={stationForm.name}
              onChange={(e) => setStationForm({ ...stationForm, name: e.target.value })}
              placeholder="Station name"
              required
            />
            <select
              value={stationForm.printer}
              onChange={(e) => setStationForm({ ...stationForm, printer: e.target.value })}
            >
              <option value="">No printer</option>
              {printers.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
            <input
              value={stationForm.sort_order}
              onChange={(e) => setStationForm({ ...stationForm, sort_order: e.target.value })}
              placeholder="Sort"
              inputMode="numeric"
            />
            <button type="submit" className="iv-btn iv-btn-ghost" disabled={busy}>
              Add station
            </button>
          </form>
        </div>
      ) : null}

      {msg ? <p className="iv-card-sub">{msg}</p> : null}
      {error ? <p className="iv-card-sub" style={{ color: "var(--bad, #b33)" }}>{error}</p> : null}
    </section>
  );
}
