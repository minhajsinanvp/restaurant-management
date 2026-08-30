"use client";

import { useEffect, useMemo, useState } from "react";
import { AdminGuard } from "@/components/admin/AdminGuard";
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

export default function BillingPage() {
  const [floors, setFloors] = useState<RestaurantFloor[]>([]);
  const [selectedFloorId, setSelectedFloorId] = useState("");
  const [areas, setAreas] = useState<FloorArea[]>([]);
  const [tables, setTables] = useState<FloorTable[]>([]);
  const [orders, setOrders] = useState<Order[]>([]);
  const [selected, setSelected] = useState<string>("");
  const [method, setMethod] = useState("CASH");
  const [rotated, setRotated] = useState(false);

  async function load() {
    const [f, a, t, o] = await Promise.all([
      apiFetch<Paginated<RestaurantFloor> | RestaurantFloor[]>("/floors/"),
      apiFetch<Paginated<FloorArea> | FloorArea[]>("/floor-areas/"),
      apiFetch<Paginated<FloorTable> | FloorTable[]>("/tables/"),
      apiFetch<Paginated<Order> | Order[]>("/orders/"),
    ]);
    const floorList = unwrapList(f);
    setFloors(floorList);
    setAreas(unwrapList(a));
    setTables(unwrapList(t));
    setOrders(unwrapList(o));
    setSelectedFloorId((prev) => {
      if (prev && floorList.some((fl) => fl.id === prev)) return prev;
      return floorList[0]?.id || "";
    });
  }

  useEffect(() => { load(); }, []);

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

  const billableCount = useMemo(
    () => tables.filter((t) => t.status === "OCCUPIED" || t.status === "BILLING").length,
    [tables],
  );

  useEffect(() => {
    if (selected && !floorTables.some((t) => t.id === selected)) setSelected("");
  }, [selectedFloorId, floorTables, selected]);

  async function closeBill() {
    if (!selected) return;
    await apiFetch("/billing/close", {
      method: "POST",
      body: JSON.stringify({ table_id: selected, method }),
    });
    setSelected("");
    load();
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
                <p className="stat-value" style={{ fontSize: 28, margin: "8px 0 16px" }}>
                  ₹{subtotal.toLocaleString("en-IN")}
                </p>
                <p className="meta-line" style={{ marginBottom: 16 }}>
                  {tableOrders.length} open order{tableOrders.length === 1 ? "" : "s"}
                </p>
                <div className="field">
                  <label>Payment method</label>
                  <select value={method} onChange={(e) => setMethod(e.target.value)}>
                    <option value="CASH">Cash</option>
                    <option value="UPI">UPI</option>
                    <option value="CARD">Card</option>
                    <option value="OTHER">Other</option>
                  </select>
                </div>
                <button className="btn btn-primary" type="button" onClick={closeBill} style={{ marginTop: 8 }}>
                  Close bill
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
