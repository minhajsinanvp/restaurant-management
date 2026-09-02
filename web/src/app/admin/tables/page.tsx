"use client";

import { FormEvent, Suspense, useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { AdminGuard } from "@/components/admin/AdminGuard";
import { Offcanvas } from "@/components/admin/Offcanvas";
import {
  FloorDesigner,
  canPlaceAreaAt,
  findAreaOriginSpot,
  nextTableName,
  FLOOR_COLS,
  FLOOR_ROWS,
  type FloorArea,
  type FloorMode,
  type FloorTable,
  type LandmarkPick,
  type RestaurantFloor,
} from "@/components/admin/FloorDesigner";
import { TableGroupsManager } from "@/components/admin/TableGroupsManager";
import { apiFetch, unwrapList, type Paginated } from "@/lib/api";
import { useAppNotice } from "@/components/ui/useAppNotice";

const AREA_PRESETS = ["Main hall", "Patio", "AC room", "Private room", "Bar"];
const SEAT_PRESETS = [2, 4, 6, 8, 10];

type PendingSpot = { area: FloorArea; x: number; y: number };

function TablesPageInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const focusTableId = searchParams.get("table");
  const focusedRef = useRef<string | null>(null);
  const [mode, setMode] = useState<FloorMode>("plan");
  const [rotated, setRotated] = useState(false);
  const [floors, setFloors] = useState<RestaurantFloor[]>([]);
  const [selectedFloorId, setSelectedFloorId] = useState("");
  const [areas, setAreas] = useState<FloorArea[]>([]);
  const [tables, setTables] = useState<FloorTable[]>([]);
  const [selectedAreaId, setSelectedAreaId] = useState("");
  const [selectedTableId, setSelectedTableId] = useState("");
  const [movingId, setMovingId] = useState<string | null>(null);
  const [movingAreaId, setMovingAreaId] = useState<string | null>(null);
  const [landmarkPick, setLandmarkPick] = useState<LandmarkPick | null>(null);
  const [areaOpen, setAreaOpen] = useState(false);
  const [floorOpen, setFloorOpen] = useState(false);
  const [tableOpen, setTableOpen] = useState(false);
  const [tableEditOpen, setTableEditOpen] = useState(false);
  const [areaName, setAreaName] = useState("");
  const [floorName, setFloorName] = useState("");
  const [pendingSpot, setPendingSpot] = useState<PendingSpot | null>(null);
  const { alert, confirm, dialog } = useAppNotice();
  const [tableForm, setTableForm] = useState({ name: "", seats: "4", is_shareable: false });

  async function load() {
    const [f, a, t] = await Promise.all([
      apiFetch<Paginated<RestaurantFloor> | RestaurantFloor[]>("/floors/"),
      apiFetch<Paginated<FloorArea> | FloorArea[]>("/floor-areas/"),
      apiFetch<Paginated<FloorTable> | FloorTable[]>("/tables/"),
    ]);
    const floorList = unwrapList(f);
    const areaList = unwrapList(a);
    setFloors(floorList);
    setAreas(areaList);
    setTables(unwrapList(t));
    setSelectedFloorId((prev) => {
      if (prev && floorList.some((fl) => fl.id === prev)) return prev;
      return floorList[0]?.id || "";
    });
  }

  useEffect(() => { load(); }, []);

  useEffect(() => {
    if (!focusTableId || !tables.length) return;
    if (focusedRef.current === focusTableId) return;
    const table = tables.find((t) => t.id === focusTableId);
    if (!table) return;
    focusedRef.current = focusTableId;
    if (table.floor_id) setSelectedFloorId(table.floor_id);
    if (table.area_id) setSelectedAreaId(table.area_id);
    setSelectedTableId(table.id);
    router.replace("/admin/tables", { scroll: false });
  }, [focusTableId, tables, router]);

  const selectedFloor = floors.find((f) => f.id === selectedFloorId);
  const floorAreas = areas.filter((a) => a.floor_id === selectedFloorId);
  const floorTables = tables.filter((t) => t.floor_id === selectedFloorId);
  const selectedArea = floorAreas.find((a) => a.id === selectedAreaId);
  const selectedTable = floorTables.find((t) => t.id === selectedTableId);

  useEffect(() => {
    setSelectedAreaId((prev) => {
      if (prev && floorAreas.some((a) => a.id === prev)) return prev;
      return floorAreas[0]?.id || "";
    });
    setSelectedTableId((prev) => {
      if (prev && tables.some((t) => t.id === prev && t.floor_id === selectedFloorId)) {
        return prev;
      }
      return "";
    });
    setMovingId(null);
    setMovingAreaId(null);
    setLandmarkPick(null);
  }, [selectedFloorId, areas, tables]);

  async function addFloor(name: string) {
    const trimmed = name.trim();
    if (!trimmed || floors.some((f) => f.name.toLowerCase() === trimmed.toLowerCase())) return;
    await apiFetch("/floors/", {
      method: "POST",
      body: JSON.stringify({ name: trimmed, sort_order: floors.length }),
    });
    await load();
  }

  async function submitFloor(e: FormEvent) {
    e.preventDefault();
    await addFloor(floorName);
    setFloorName("");
    setFloorOpen(false);
  }

  async function patchFloor(id: string, patch: Partial<RestaurantFloor>) {
    await apiFetch(`/floors/${id}/`, { method: "PATCH", body: JSON.stringify(patch) });
    await load();
  }

  async function addArea(name: string) {
    const trimmed = name.trim();
    if (!trimmed || !selectedFloorId) return;
    if (floorAreas.some((a) => a.name.toLowerCase() === trimmed.toLowerCase())) return;
    const spot = findAreaOriginSpot(floorAreas);
    await apiFetch("/floor-areas/", {
      method: "POST",
      body: JSON.stringify({ name: trimmed, floor: selectedFloorId, sort_order: floorAreas.length + 1, ...spot }),
    });
    await load();
  }

  async function submitArea(e: FormEvent) {
    e.preventDefault();
    await addArea(areaName);
    setAreaName("");
    setAreaOpen(false);
  }

  async function patchArea(id: string, patch: Partial<FloorArea>) {
    await apiFetch(`/floor-areas/${id}/`, { method: "PATCH", body: JSON.stringify(patch) });
    await load();
  }

  async function renameArea(area: FloorArea, name: string) {
    const trimmed = name.trim();
    if (!trimmed || trimmed === area.name) return;
    if (floorAreas.some((a) => a.id !== area.id && a.name.toLowerCase() === trimmed.toLowerCase())) {
      alert("An area with that name already exists on this floor.");
      return;
    }
    await patchArea(area.id, { name: trimmed });
  }

  async function removeArea(area: FloorArea) {
    const areaTables = floorTables.filter((t) => t.area_id === area.id);
    const busy = areaTables.filter((t) => t.status !== "FREE");
    if (busy.length) {
      alert(`Cannot remove ${area.name} — ${busy.length} table(s) are occupied or billing. Clear them first.`);
      return;
    }
    const msg = areaTables.length
      ? `Remove ${area.name} and its ${areaTables.length} table(s)?`
      : `Remove ${area.name}?`;
    confirm("Remove area?", msg, async () => {
      await apiFetch(`/floor-areas/${area.id}/`, { method: "DELETE" });
      if (selectedAreaId === area.id) setSelectedAreaId("");
      if (movingAreaId === area.id) setMovingAreaId(null);
      await load();
    }, { primaryLabel: "Remove", tone: "danger" });
  }

  async function moveArea(area: FloorArea, x: number, y: number) {
    if (!canPlaceAreaAt(floorAreas, area.id, x, y, area.layout_w, area.layout_h)) return;
    await patchArea(area.id, { layout_x: x, layout_y: y });
    setMovingAreaId(null);
    setSelectedAreaId(area.id);
  }

  async function resizeArea(
    area: FloorArea,
    layout: Pick<FloorArea, "layout_x" | "layout_y" | "layout_w" | "layout_h">,
  ) {
    if (!canPlaceAreaAt(floorAreas, area.id, layout.layout_x, layout.layout_y, layout.layout_w, layout.layout_h)) {
      return;
    }
    await patchArea(area.id, layout);
    setSelectedAreaId(area.id);
  }

  function openPlaceTable(area: FloorArea, x: number, y: number) {
    setPendingSpot({ area, x, y });
    setTableForm({ name: nextTableName(area.id, tables), seats: "4", is_shareable: false });
    setTableOpen(true);
  }

  async function submitTable(e: FormEvent) {
    e.preventDefault();
    if (!pendingSpot) return;
    const seats = Number(tableForm.seats);
    const name = tableForm.name.trim();
    if (!name || seats < 1) return;
    if (tables.some((t) => t.name.toLowerCase() === name.toLowerCase())) {
      alert(`Table name "${name}" is already in use. Choose a different name.`);
      return;
    }
    try {
      await apiFetch("/tables/", {
        method: "POST",
        body: JSON.stringify({
          name,
          seats,
          area: pendingSpot.area.id,
          floor_x: pendingSpot.x,
          floor_y: pendingSpot.y,
          sort_order: floorTables.length + 1,
        }),
      });
      setTableOpen(false);
      setPendingSpot(null);
      await load();
    } catch {
      alert("Could not place table. That name may already exist — try another.");
    }
  }

  async function saveSelectedTable(e: FormEvent) {
    e.preventDefault();
    if (!selectedTable) return;
    const seats = Number(tableForm.seats);
    if (!tableForm.name.trim() || seats < 1) return;
    await apiFetch(`/tables/${selectedTable.id}/`, {
      method: "PATCH",
      body: JSON.stringify({
        name: tableForm.name.trim(),
        seats,
        is_shareable: tableForm.is_shareable,
      }),
    });
    await load();
  }

  async function removeTable(table: FloorTable) {
    if (table.status !== "FREE") {
      alert(`Cannot remove ${table.name} — table is ${table.status === "BILLING" ? "billing" : "occupied"}. Clear it first.`);
      return;
    }
    confirm(
      "Remove table?",
      `Remove ${table.name} (${table.seats} seats) from the floor?`,
      async () => {
        await apiFetch(`/tables/${table.id}/`, { method: "DELETE" });
        if (selectedTableId === table.id) setSelectedTableId("");
        if (movingId === table.id) setMovingId(null);
        await load();
      },
      { primaryLabel: "Remove", tone: "danger" },
    );
  }

  async function moveTable(table: FloorTable, area: FloorArea, x: number, y: number) {
    await apiFetch(`/tables/${table.id}/`, {
      method: "PATCH",
      body: JSON.stringify({ area: area.id, floor_x: x, floor_y: y }),
    });
    setMovingId(null);
    await load();
  }

  async function updateLandmark(kind: LandmarkPick, leftPct: number, topPct: number) {
    if (!selectedFloorId) return;
    const x = Math.min(FLOOR_COLS - 1, Math.max(0, Math.floor((leftPct / 100) * FLOOR_COLS)));
    const y = Math.min(FLOOR_ROWS - 1, Math.max(0, Math.floor((topPct / 100) * FLOOR_ROWS)));
    const patch =
      kind === "entrance"
        ? { entrance_left_pct: leftPct, entrance_top_pct: topPct, entrance_x: x, entrance_y: y }
        : { billing_left_pct: leftPct, billing_top_pct: topPct, billing_x: x, billing_y: y };
    await patchFloor(selectedFloorId, patch);
    setLandmarkPick(null);
  }

  function handleCellClick(x: number, y: number, area: FloorArea | null) {
    if (mode === "zones") return;
    if (mode === "tables" && area) {
      if (movingId) {
        const table = floorTables.find((t) => t.id === movingId);
        if (table) moveTable(table, area, x, y);
        return;
      }
      openPlaceTable(area, x, y);
    }
  }

  function selectTable(table: FloorTable) {
    if (mode !== "tables") return;
    if (movingId === table.id) {
      setMovingId(null);
      return;
    }
    if (movingId) return;
    setSelectedTableId(table.id);
    setTableForm({ name: table.name, seats: String(table.seats), is_shareable: !!table.is_shareable });
    setTableEditOpen(true);
  }

  function switchMode(next: FloorMode) {
    if (next === "tables" && !floorAreas.length) return;
    setLandmarkPick(null);
    setMovingId(null);
    setMovingAreaId(null);
    setTableEditOpen(false);
    setMode(next);
  }

  return (
    <AdminGuard>
      <div className="fp-setup-page">
      <div className="page-head fp-setup-head">
        <div>
          <h1>Restaurant floor</h1>
          <p>Set up each floor, mark entrance & billing counter, draw areas, then place tables.</p>
        </div>
        <div className="page-actions">
          <button type="button" className="btn btn-ghost" onClick={() => setRotated((r) => !r)}>
            {rotated ? "Normal view" : "Rotate view"}
          </button>
          {movingId || movingAreaId ? (
            <button type="button" className="btn btn-ghost" onClick={() => { setMovingId(null); setMovingAreaId(null); }}>
              Cancel move
            </button>
          ) : null}
        </div>
      </div>

      <div className="fp-steps">
        <button type="button" className={`fp-step${mode === "plan" ? " is-active" : ""}`} onClick={() => switchMode("plan")}>
          <span className="fp-step-num">1</span>
          Floor plan
        </button>
        <button type="button" className={`fp-step${mode === "zones" ? " is-active" : ""}`} onClick={() => switchMode("zones")}>
          <span className="fp-step-num">2</span>
          Draw areas
        </button>
        <button
          type="button"
          className={`fp-step${mode === "tables" ? " is-active" : ""}`}
          onClick={() => switchMode("tables")}
          disabled={!floorAreas.length}
        >
          <span className="fp-step-num">3</span>
          Place tables
        </button>
        <button
          type="button"
          className={`fp-step${mode === "groups" ? " is-active" : ""}`}
          onClick={() => switchMode("groups")}
          disabled={!floorTables.length}
        >
          <span className="fp-step-num">4</span>
          Table groups
        </button>
        <button type="button" className={`fp-step${mode === "live" ? " is-active" : ""}`} onClick={() => switchMode("live")}>
          <span className="fp-step-num">✓</span>
          Live view
        </button>
      </div>

      {mode === "plan" ? (
        <p className="fp-setup-intro">
          Choose a floor, place the <strong>entrance</strong> and <strong>billing counter</strong> so staff know where they are. Use <strong>Rotate view</strong> if needed.
        </p>
      ) : null}
      {mode === "zones" ? (
        <p className="fp-setup-intro">
          Draw dining areas on the floor. Select an area, then <strong>drag it</strong> or hover to see where it fits — tap any valid spot to place. No need to hit the corner cell.
        </p>
      ) : null}
      {mode === "tables" ? (
        <p className="fp-setup-intro">
          Click open space inside an area to add a table, or <strong>drag a table</strong> to move it. No grid squares inside areas — just the table icons.
        </p>
      ) : null}
      {mode === "groups" ? (
        <p className="fp-setup-intro">
          Set up <strong>shared seating</strong> for communal tables, or link multiple tables as a <strong>family / combined</strong> party that bills together.
        </p>
      ) : null}

      <div className="fp-floor-tabs">
        {floors.map((floor) => (
          <button
            key={floor.id}
            type="button"
            className={`fp-floor-tab${selectedFloorId === floor.id ? " is-active" : ""}`}
            onClick={() => setSelectedFloorId(floor.id)}
          >
            {floor.name}
            <span>{floor.table_count ?? 0} tbl</span>
          </button>
        ))}
        <button type="button" className="fp-floor-tab fp-floor-tab-add" onClick={() => { setFloorName(""); setFloorOpen(true); }}>
          + Add floor
        </button>
      </div>

      {mode === "groups" ? (
        <TableGroupsManager tables={tables} onChanged={load} />
      ) : (
      <div className="fp-design-full">
        {mode === "plan" ? (
          <div className="fp-floor-toolbar">
            <div className="fp-landmark-actions">
              <button
                type="button"
                className={`btn btn-ghost fp-landmark-btn${landmarkPick === "entrance" ? " is-active" : ""}`}
                onClick={() => setLandmarkPick((p) => (p === "entrance" ? null : "entrance"))}
              >
                <span className="material-symbols-outlined">door_front</span>
                Place entrance
              </button>
              <button
                type="button"
                className={`btn btn-ghost fp-landmark-btn${landmarkPick === "billing" ? " is-active" : ""}`}
                onClick={() => setLandmarkPick((p) => (p === "billing" ? null : "billing"))}
              >
                <span className="material-symbols-outlined">point_of_sale</span>
                Place billing counter
              </button>
            </div>
            {landmarkPick ? (
              <p className="fp-toolbar-hint">
                Tap anywhere on the floor to place the {landmarkPick === "entrance" ? "entrance" : "billing counter"}, or drag an existing marker to move it.
              </p>
            ) : null}
            <button type="button" className="btn btn-primary fp-toolbar-next" onClick={() => { setLandmarkPick(null); switchMode("zones"); }}>
              Next — draw areas
            </button>
          </div>
        ) : null}

        {mode === "zones" ? (
          <div className="fp-floor-toolbar">
            <button type="button" className="btn btn-ghost" onClick={() => { setAreaName(""); setAreaOpen(true); }}>
              + Add area
            </button>
            <div className="fp-preset-row">
              {AREA_PRESETS.filter((p) => !floorAreas.some((a) => a.name.toLowerCase() === p.toLowerCase())).map((preset) => (
                <button key={preset} type="button" className="fp-preset-btn" onClick={() => addArea(preset)}>
                  + {preset}
                </button>
              ))}
            </div>
            {selectedArea ? (
              <div className="fp-toolbar-area-actions">
                <span className="fp-toolbar-label">Selected: rename on the area, drag corners to resize</span>
                <button
                  type="button"
                  className="btn btn-ghost"
                  onClick={() => { setMovingAreaId(selectedArea.id); setSelectedAreaId(""); }}
                >
                  Move
                </button>
                <button type="button" className="btn btn-danger" onClick={() => removeArea(selectedArea)}>
                  Remove
                </button>
              </div>
            ) : movingAreaId ? (
              <p className="fp-toolbar-hint">Drag the area on the floor, or hover and tap where the full zone fits.</p>
            ) : (
              <p className="fp-toolbar-hint">Click an area to select it, then drag a corner to resize or rename on the floor.</p>
            )}
            {floorAreas.length ? (
              <button type="button" className="btn btn-primary fp-toolbar-next" onClick={() => switchMode("tables")}>
                Next — place tables
              </button>
            ) : null}
          </div>
        ) : null}

        {mode === "tables" ? (
          <div className="fp-floor-toolbar">
            <p className="fp-toolbar-hint">
              {floorTables.length} tables · {floorTables.reduce((s, t) => s + t.seats, 0)} seats — click inside an area to add a table, or click a table to edit.
            </p>
          </div>
        ) : null}

        <FloorDesigner
          areas={floorAreas}
          tables={floorTables}
          mode={mode}
          floor={selectedFloor}
          rotated={rotated}
          selectedAreaId={selectedAreaId}
          selectedTableId={selectedTableId}
          movingTableId={movingId ?? undefined}
          movingAreaId={movingAreaId ?? undefined}
          landmarkPick={landmarkPick}
          onAreaClick={(area) => { setSelectedAreaId(area.id); setMovingAreaId(null); }}
          onAreaRemove={mode === "zones" ? removeArea : undefined}
          onAreaMove={mode === "zones" ? (area, x, y) => moveArea(area, x, y) : undefined}
          onAreaResize={mode === "zones" ? resizeArea : undefined}
          onAreaRename={mode === "zones" ? renameArea : undefined}
          onCellClick={handleCellClick}
          onTableClick={selectTable}
          onTableRemove={mode === "tables" ? removeTable : undefined}
          onTableMove={mode === "tables" ? (table, x, y, area) => moveTable(table, area, x, y) : undefined}
          onModeChange={switchMode}
          tablesNavDisabled={!floorAreas.length}
          onLandmarkPlace={mode === "plan" ? (kind, leftPct, topPct) => updateLandmark(kind, leftPct, topPct) : undefined}
          onLandmarkMove={mode === "plan" ? (kind, leftPct, topPct) => updateLandmark(kind, leftPct, topPct) : undefined}
        />
      </div>
      )}

      <Offcanvas
        open={tableEditOpen && !!selectedTable}
        title="Edit table"
        onClose={() => { setTableEditOpen(false); setSelectedTableId(""); }}
        onSubmit={async (e) => {
          await saveSelectedTable(e);
          setTableEditOpen(false);
        }}
        submitLabel="Save table"
      >
        {selectedTable ? (
          <>
            <div className="field">
              <label>Table name</label>
              <input
                value={tableForm.name}
                onChange={(e) => setTableForm({ ...tableForm, name: e.target.value })}
                required
                autoFocus
              />
            </div>
            <div className="field">
              <label>Seats</label>
              <input
                type="number"
                min="1"
                max="20"
                value={tableForm.seats}
                onChange={(e) => setTableForm({ ...tableForm, seats: e.target.value })}
                required
              />
            </div>
            <div className="fp-seat-presets">
              {SEAT_PRESETS.map((n) => (
                <button key={n} type="button" className="fp-preset-btn" onClick={() => setTableForm({ ...tableForm, seats: String(n) })}>
                  {n} seats
                </button>
              ))}
            </div>
            {!selectedTable.group_id ? (
              <label className="fp-shareable-toggle">
                <input
                  type="checkbox"
                  checked={tableForm.is_shareable}
                  onChange={(e) => setTableForm({ ...tableForm, is_shareable: e.target.checked })}
                />
                <span>
                  <strong>Shared seating</strong>
                  <span className="meta-line">Allow multiple parties to order at this table</span>
                </span>
              </label>
            ) : (
              <p className="meta-line">
                In group <strong>{selectedTable.group_name}</strong> ({selectedTable.group_kind?.toLowerCase()}).
                Edit membership under Table groups.
              </p>
            )}
            <button
              type="button"
              className="btn btn-ghost"
              style={{ width: "100%", marginTop: 12 }}
              onClick={() => { setTableEditOpen(false); setMovingId(selectedTable.id); setSelectedTableId(""); }}
            >
              Move on floor
            </button>
            <button
              type="button"
              className="btn btn-danger"
              style={{ width: "100%", marginTop: 8 }}
              onClick={() => { removeTable(selectedTable); setTableEditOpen(false); }}
            >
              Remove table
            </button>
          </>
        ) : null}
      </Offcanvas>

      <Offcanvas open={floorOpen} title="Add floor" onClose={() => setFloorOpen(false)} onSubmit={submitFloor} submitLabel="Add floor">
        <div className="field">
          <label>Floor name</label>
          <input value={floorName} onChange={(e) => setFloorName(e.target.value)} placeholder="e.g. 1st floor" required autoFocus />
        </div>
      </Offcanvas>

      <Offcanvas open={areaOpen} title="Add dining area" onClose={() => setAreaOpen(false)} onSubmit={submitArea} submitLabel="Add area">
        <div className="field">
          <label>Area name</label>
          <input value={areaName} onChange={(e) => setAreaName(e.target.value)} placeholder="e.g. Main hall" required autoFocus />
        </div>
      </Offcanvas>

      <Offcanvas
        open={tableOpen}
        title="Place table"
        onClose={() => { setTableOpen(false); setPendingSpot(null); }}
        onSubmit={submitTable}
        submitLabel="Place on floor"
      >
        {pendingSpot ? (
          <>
            <p className="meta-line" style={{ marginBottom: 12 }}>
              In <strong>{pendingSpot.area.name}</strong> — set name and how many seats this table has.
            </p>
            <div className="field">
              <label>Table name</label>
              <input
                value={tableForm.name}
                onChange={(e) => setTableForm({ ...tableForm, name: e.target.value })}
                placeholder="e.g. T1"
                required
                autoFocus
              />
            </div>
            <div className="field">
              <label>Number of seats</label>
              <input
                type="number"
                min="1"
                max="20"
                value={tableForm.seats}
                onChange={(e) => setTableForm({ ...tableForm, seats: e.target.value })}
                required
              />
            </div>
            <div className="fp-seat-presets">
              <span className="meta-line">Quick pick:</span>
              {SEAT_PRESETS.map((n) => (
                <button key={n} type="button" className="fp-preset-btn" onClick={() => setTableForm({ ...tableForm, seats: String(n) })}>
                  {n} seats
                </button>
              ))}
            </div>
          </>
        ) : null}
      </Offcanvas>
      </div>
      {dialog}
    </AdminGuard>
  );
}

export default function TablesPage() {
  return (
    <Suspense fallback={<AdminGuard><p className="meta-line">Loading tables…</p></AdminGuard>}>
      <TablesPageInner />
    </Suspense>
  );
}
