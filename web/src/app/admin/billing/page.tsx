"use client";

import { Suspense, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import { AdminGuard } from "@/components/admin/AdminGuard";
import {
  CashTenderPanel,
  cashTenderBlocksClose,
  parseCashTendered,
} from "@/components/admin/CashTenderPanel";
import {
  FloorDesigner,
  type FloorArea,
  type FloorTable,
  type RestaurantFloor,
} from "@/components/admin/FloorDesigner";
import { apiFetch, unwrapList, type Paginated } from "@/lib/api";

type Order = {
  id: string;
  table_id: string;
  table_name: string;
  status: string;
  items: { unit_price: number; qty: number }[];
};

type Settings = { tax_percent: number };

function BillingPageInner() {
  const searchParams = useSearchParams();
  const [floors, setFloors] = useState<RestaurantFloor[]>([]);
  const [selectedFloorId, setSelectedFloorId] = useState("");
  const [areas, setAreas] = useState<FloorArea[]>([]);
  const [tables, setTables] = useState<FloorTable[]>([]);
  const [orders, setOrders] = useState<Order[]>([]);
  const [selected, setSelected] = useState<string>("");
  const [method, setMethod] = useState("CASH");
  const [cashGiven, setCashGiven] = useState("");
  const [taxPercent, setTaxPercent] = useState(5);
  const [closing, setClosing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [rotated, setRotated] = useState(false);

  async function load() {
    const [f, a, t, o, s] = await Promise.all([
      apiFetch<Paginated<RestaurantFloor> | RestaurantFloor[]>("/floors/"),
      apiFetch<Paginated<FloorArea> | FloorArea[]>("/floor-areas/"),
      apiFetch<Paginated<FloorTable> | FloorTable[]>("/tables/"),
      apiFetch<Paginated<Order> | Order[]>("/orders/"),
      apiFetch<Settings>("/settings").catch(() => ({ tax_percent: 5 })),
    ]);
    const floorList = unwrapList(f);
    const tableList = unwrapList(t);
    setFloors(floorList);
    setAreas(unwrapList(a));
    setTables(tableList);
    setOrders(unwrapList(o));
    setTaxPercent(s.tax_percent ?? 5);
    setSelectedFloorId((prev) => {
      if (prev && floorList.some((fl) => fl.id === prev)) return prev;
      return floorList[0]?.id || "";
    });
    return tableList;
  }

  useEffect(() => {
    load();
  }, []);

  useEffect(() => {
    const tid = searchParams.get("table");
    if (!tid || tables.length === 0) return;
    const match = tables.find((t) => t.id === tid);
    if (!match) return;
    setSelected(tid);
    if (match.floor_id) setSelectedFloorId(match.floor_id);
  }, [searchParams, tables]);

  useEffect(() => {
    setCashGiven("");
    setError(null);
  }, [selected, method]);

  const selectedFloor = floors.find((f) => f.id === selectedFloorId);
  const floorAreas = areas.filter((a) => a.floor_id === selectedFloorId);
  const floorTables = tables.filter((t) => t.floor_id === selectedFloorId);
  const selectedTable = floorTables.find((t) => t.id === selected);
  const tableOrders = orders.filter(
    (o) => o.table_id === selected && !["PAID", "CANCELLED"].includes(o.status),
  );
  const subtotal = tableOrders.reduce(
    (s, o) => s + o.items.reduce((a, i) => a + i.unit_price * i.qty, 0),
    0,
  );
  const tax = Math.round(subtotal * taxPercent / 100);
  const billTotal = subtotal + tax;

  const billableCount = useMemo(
    () => tables.filter((t) => t.status === "OCCUPIED" || t.status === "BILLING").length,
    [tables],
  );

  const blockClose = method === "CASH" && cashTenderBlocksClose(billTotal, cashGiven);

  useEffect(() => {
    if (selected && !tables.some((t) => t.id === selected)) setSelected("");
  }, [selectedFloorId, tables, selected]);

  async function closeBill() {
    if (!selected || blockClose) return;
    setClosing(true);
    setError(null);
    try {
      const body: { table_id: string; method: string; amount_tendered?: number } = {
        table_id: selected,
        method,
      };
      if (method === "CASH") {
        const tendered = parseCashTendered(cashGiven);
        if (tendered != null) body.amount_tendered = tendered;
      }
      await apiFetch("/billing/close", {
        method: "POST",
        body: JSON.stringify(body),
      });
      setSelected("");
      setCashGiven("");
      load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not close bill");
    } finally {
      setClosing(false);
    }
  }

  return (
    <AdminGuard>
      <div className="page-head">
        <div>
          <h1>Billing</h1>
          <p>Use entrance & billing markers to orient — tap a seated table to take payment · {billableCount} ready</p>
        </div>
        <button type="button" className="btn btn-ghost" onClick={() => setRotated((r) => !r)}>
          {rotated ? "Normal view" : "Rotate view"}
        </button>
      </div>

      {floors.length > 1 ? (
        <div className="fp-floor-tabs">
          {floors.map((floor) => {
            const count = tables.filter(
              (t) => t.floor_id === floor.id && (t.status === "OCCUPIED" || t.status === "BILLING"),
            ).length;
            return (
              <button
                key={floor.id}
                type="button"
                className={`fp-floor-tab${selectedFloorId === floor.id ? " is-active" : ""}`}
                onClick={() => setSelectedFloorId(floor.id)}
              >
                {floor.name}
                {count ? <span>{count} bill</span> : null}
              </button>
            );
          })}
        </div>
      ) : null}

      <div className="two-col">
        <div className="panel" style={{ padding: 12, overflow: "hidden" }}>
          <FloorDesigner
            areas={floorAreas}
            tables={floorTables}
            mode="select"
            floor={selectedFloor}
            rotated={rotated}
            selectedTableId={selected}
            selectableStatuses={["OCCUPIED", "BILLING"]}
            onTableClick={(table) => setSelected(table.id)}
          />
        </div>

        <div className="panel">
          <div className="panel-toolbar">
            <strong className="section-title">Bill summary</strong>
          </div>
          <div className="dash-panel-body" style={{ paddingTop: 0 }}>
            {selected && selectedTable ? (
              <>
                <p style={{ marginTop: 0 }}>
                  <strong>{selectedTable.name}</strong>
                  {selectedTable.area_name ? ` · ${selectedTable.area_name}` : ""}
                  {selectedFloor && floors.length > 1 ? ` · ${selectedFloor.name}` : ""}
                </p>
                <p className="stat-value" style={{ fontSize: 28, margin: "8px 0 8px" }}>
                  ₹{billTotal.toLocaleString("en-IN")}
                </p>
                <p className="meta-line" style={{ marginBottom: 16 }}>
                  {tableOrders.length} open order{tableOrders.length === 1 ? "" : "s"}
                  {tax > 0 ? ` · subtotal ₹${subtotal.toLocaleString("en-IN")} + tax ₹${tax.toLocaleString("en-IN")}` : ""}
                </p>
                <div className="field">
                  <label>Payment method</label>
                  <select
                    value={method}
                    onChange={(e) => setMethod(e.target.value)}
                    disabled={closing}
                  >
                    <option value="CASH">Cash</option>
                    <option value="UPI">UPI</option>
                    <option value="CARD">Card</option>
                    <option value="OTHER">Other</option>
                  </select>
                </div>
                {method === "CASH" ? (
                  <CashTenderPanel
                    billTotal={billTotal}
                    cashGiven={cashGiven}
                    onCashGivenChange={setCashGiven}
                    disabled={closing}
                  />
                ) : null}
                {error ? <p className="cash-tender-balance is-short">{error}</p> : null}
                <button
                  className="btn btn-primary"
                  type="button"
                  onClick={closeBill}
                  style={{ marginTop: 8 }}
                  disabled={closing || blockClose || billTotal <= 0}
                >
                  {closing ? "Closing…" : "Close bill"}
                </button>
              </>
            ) : (
              <p className="dash-empty">Tap a yellow or gold table on the floor plan.</p>
            )}
          </div>
        </div>
      </div>
    </AdminGuard>
  );
}

export default function BillingPage() {
  return (
    <Suspense fallback={<AdminGuard><p className="meta-line">Loading billing…</p></AdminGuard>}>
      <BillingPageInner />
    </Suspense>
  );
}
