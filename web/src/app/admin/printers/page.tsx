"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { AdminGuard } from "@/components/admin/AdminGuard";
import { Offcanvas } from "@/components/admin/Offcanvas";
import { apiFetch, unwrapList, type Paginated } from "@/lib/api";
import { useAppNotice } from "@/components/ui/useAppNotice";
import { useIntervalPoll } from "@/lib/useIntervalPoll";

type Printer = {
  id: string;
  name: string;
  host: string | null;
  port: number;
  connection: string;
  purpose?: string;
  is_active: boolean;
  online: boolean;
  last_seen_at: string | null;
  last_error: string;
};

type Station = {
  id: string;
  name: string;
  sort_order: number;
  printer: string | null;
  printer_name: string | null;
};

const emptyPrinter = { name: "", host: "", port: "9100", connection: "LAN", purpose: "CASHIER" };
const emptyStation = { name: "", printer: "", sort_order: "0" };

export default function PrintersPage() {
  const [printers, setPrinters] = useState<Printer[]>([]);
  const [stations, setStations] = useState<Station[]>([]);
  const [openPrinter, setOpenPrinter] = useState(false);
  const [openStation, setOpenStation] = useState(false);
  const [printerForm, setPrinterForm] = useState(emptyPrinter);
  const [stationForm, setStationForm] = useState(emptyStation);
  const { alert, success, dialog } = useAppNotice();

  const load = useCallback(async () => {
    const [p, s] = await Promise.all([
      apiFetch<Paginated<Printer> | Printer[]>("/printers/"),
      apiFetch<Paginated<Station> | Station[]>("/kitchen-stations/"),
    ]);
    setPrinters(unwrapList(p));
    setStations(unwrapList(s));
  }, []);

  useEffect(() => {
    load();
  }, [load]);
  useIntervalPoll(load, 15000);

  async function addPrinter(e: FormEvent) {
    e.preventDefault();
    await apiFetch("/printers/", {
      method: "POST",
      body: JSON.stringify({
        name: printerForm.name,
        host: printerForm.host,
        port: Number(printerForm.port),
        connection: printerForm.connection,
        purpose: printerForm.purpose,
      }),
    });
    setPrinterForm(emptyPrinter);
    setOpenPrinter(false);
    success("Printer added");
    load();
  }

  async function addStation(e: FormEvent) {
    e.preventDefault();
    await apiFetch("/kitchen-stations/", {
      method: "POST",
      body: JSON.stringify({
        name: stationForm.name,
        sort_order: Number(stationForm.sort_order) || 0,
        printer: stationForm.printer || null,
      }),
    });
    setStationForm(emptyStation);
    setOpenStation(false);
    success("Station added");
    load();
  }

  async function testPrint(id: string) {
    await apiFetch(`/printers/${id}/test`, { method: "POST" });
    alert("Test print queued", "Stub printer received the job / heartbeat marked.");
    load();
  }

  async function ping(id: string) {
    await apiFetch(`/printers/${id}/heartbeat/`, { method: "POST", body: "{}" });
    load();
  }

  return (
    <AdminGuard>
      <div className="page-head">
        <div>
          <h1>Printers &amp; stations</h1>
          <p>Dynamic kitchen routing. Online status from heartbeats.</p>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <button
            className="btn btn-ghost"
            type="button"
            onClick={() => {
              setStationForm(emptyStation);
              setOpenStation(true);
            }}
          >
            Add station
          </button>
          <button
            className="btn btn-primary"
            type="button"
            onClick={() => {
              setPrinterForm(emptyPrinter);
              setOpenPrinter(true);
            }}
          >
            Add printer
          </button>
        </div>
      </div>

      <h2 style={{ fontSize: 16, marginTop: 8 }}>Printers</h2>
      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>Name</th>
              <th>Purpose</th>
              <th>Link</th>
              <th>Host</th>
              <th>Port</th>
              <th>Status</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {printers.map((p) => (
              <tr key={p.id}>
                <td>{p.name}</td>
                <td>{p.purpose || "ANY"}</td>
                <td>{p.connection || "LAN"}</td>
                <td>{p.host}</td>
                <td>{p.port}</td>
                <td>
                  <span className={p.online ? "badge ok" : "badge warn"}>
                    {p.online ? "Online" : "Offline"}
                  </span>
                  {p.last_error ? (
                    <span className="meta-line" style={{ display: "block" }}>
                      {p.last_error}
                    </span>
                  ) : null}
                </td>
                <td style={{ display: "flex", gap: 6 }}>
                  <button className="btn btn-ghost" type="button" onClick={() => testPrint(p.id)}>
                    Test
                  </button>
                  <button className="btn btn-ghost" type="button" onClick={() => ping(p.id)}>
                    Ping
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <h2 style={{ fontSize: 16, marginTop: 24 }}>Kitchen stations</h2>
      <p className="meta-line">Map categories/menu items to a station so KOTs route correctly.</p>
      <div className="table-wrap">
        <table className="data-table">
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
                <td>{s.name}</td>
                <td>{s.printer_name || "— (falls back to first printer)"}</td>
                <td>{s.sort_order}</td>
              </tr>
            ))}
            {stations.length === 0 ? (
              <tr>
                <td colSpan={3} className="meta-line">
                  No stations yet — all KOTs go to the first active printer.
                </td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </div>

      <Offcanvas
        open={openPrinter}
        title="Add printer"
        onClose={() => setOpenPrinter(false)}
        onSubmit={addPrinter}
        submitLabel="Add printer"
      >
        <div className="field">
          <label>Name</label>
          <input
            value={printerForm.name}
            onChange={(e) => setPrinterForm({ ...printerForm, name: e.target.value })}
            placeholder="Kitchen Printer"
            required
          />
        </div>
        <div className="field">
          <label>Purpose</label>
          <select
            value={printerForm.purpose}
            onChange={(e) => setPrinterForm({ ...printerForm, purpose: e.target.value })}
          >
            <option value="CASHIER">Cashier (bills — PC agent)</option>
            <option value="KITCHEN">Kitchen (KOT — mobile)</option>
            <option value="ANY">Any</option>
          </select>
        </div>
        <div className="field">
          <label>Connection</label>
          <select
            value={printerForm.connection}
            onChange={(e) => setPrinterForm({ ...printerForm, connection: e.target.value })}
          >
            <option value="LAN">LAN</option>
            <option value="WIFI">Wi‑Fi</option>
            <option value="USB">USB</option>
            <option value="BT">Bluetooth</option>
          </select>
        </div>
        <div className="field">
          <label>Host IP</label>
          <input
            value={printerForm.host}
            onChange={(e) => setPrinterForm({ ...printerForm, host: e.target.value })}
            placeholder="192.168.1.50"
          />
        </div>
        <div className="field">
          <label>Port</label>
          <input
            value={printerForm.port}
            onChange={(e) => setPrinterForm({ ...printerForm, port: e.target.value })}
            placeholder="9100"
            inputMode="numeric"
            required
          />
        </div>
      </Offcanvas>

      <Offcanvas
        open={openStation}
        title="Add kitchen station"
        onClose={() => setOpenStation(false)}
        onSubmit={addStation}
        submitLabel="Add station"
      >
        <div className="field">
          <label>Name</label>
          <input
            value={stationForm.name}
            onChange={(e) => setStationForm({ ...stationForm, name: e.target.value })}
            placeholder="Tandoor"
            required
          />
        </div>
        <div className="field">
          <label>Printer</label>
          <select
            value={stationForm.printer}
            onChange={(e) => setStationForm({ ...stationForm, printer: e.target.value })}
          >
            <option value="">— none —</option>
            {printers.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label>Sort order</label>
          <input
            value={stationForm.sort_order}
            onChange={(e) => setStationForm({ ...stationForm, sort_order: e.target.value })}
            inputMode="numeric"
          />
        </div>
      </Offcanvas>
      {dialog}
    </AdminGuard>
  );
}
