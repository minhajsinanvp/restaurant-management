"use client";

import { useCallback, useEffect, useRef, useState, type CSSProperties } from "react";
import { FloorTableIcon } from "@/components/admin/FloorTableIcon";
import "@/styles/floor-plan.css";

export const FLOOR_COLS = 18;
export const FLOOR_ROWS = 12;
export const AREA_MIN_W = 4;
export const AREA_MIN_H = 3;

export type RestaurantFloor = {
  id: string;
  name: string;
  sort_order: number;
  entrance_x: number | null;
  entrance_y: number | null;
  entrance_left_pct?: number | null;
  entrance_top_pct?: number | null;
  billing_x: number | null;
  billing_y: number | null;
  billing_left_pct?: number | null;
  billing_top_pct?: number | null;
  area_count?: number;
  table_count?: number;
};

export type FloorArea = {
  id: string;
  floor_id: string;
  name: string;
  sort_order: number;
  layout_x: number;
  layout_y: number;
  layout_w: number;
  layout_h: number;
  table_count?: number;
};

export type FloorTable = {
  id: string;
  name: string;
  seats: number;
  status: string;
  area_id: string | null;
  area_name?: string | null;
  floor_x: number;
  floor_y: number;
  floor_id?: string | null;
  is_shareable?: boolean;
  group_id?: string | null;
  group_name?: string | null;
  group_kind?: string | null;
  group_primary_table_id?: string | null;
  group_table_ids?: string[];
  group_table_names?: string[];
};

export type FloorMode = "plan" | "zones" | "tables" | "groups" | "live" | "select";

const ZONE_COLORS = [
  "fp-zone-a",
  "fp-zone-b",
  "fp-zone-c",
  "fp-zone-d",
  "fp-zone-e",
  "fp-zone-f",
];

const FLOOR_ZOOM_MIN = 0.75;
const FLOOR_ZOOM_MAX = 2;
const FLOOR_ZOOM_STEP = 0.25;

export type LandmarkPick = "entrance" | "billing";

type FloorDesignerProps = {
  areas: FloorArea[];
  tables: FloorTable[];
  mode: FloorMode;
  floor?: RestaurantFloor | null;
  rotated?: boolean;
  selectedAreaId?: string;
  selectedTableId?: string;
  movingTableId?: string;
  movingAreaId?: string;
  landmarkPick?: LandmarkPick | null;
  onAreaClick?: (area: FloorArea) => void;
  onAreaRemove?: (area: FloorArea) => void;
  onAreaMove?: (area: FloorArea, x: number, y: number) => void;
  onAreaResize?: (area: FloorArea, layout: Pick<FloorArea, "layout_x" | "layout_y" | "layout_w" | "layout_h">) => void;
  onAreaRename?: (area: FloorArea, name: string) => void;
  onCellClick?: (x: number, y: number, area: FloorArea | null) => void;
  onTableClick?: (table: FloorTable) => void;
  onTableMove?: (table: FloorTable, x: number, y: number, area: FloorArea) => void;
  onTableRemove?: (table: FloorTable) => void;
  selectableStatuses?: string[];
  canSelectTable?: (table: FloorTable) => boolean;
  selectedTableIds?: string[];
  onModeChange?: (mode: FloorMode) => void;
  tablesNavDisabled?: boolean;
  onLandmarkPlace?: (kind: LandmarkPick, leftPct: number, topPct: number) => void;
  onLandmarkMove?: (kind: LandmarkPick, leftPct: number, topPct: number) => void;
};

function canPlaceTableAt(
  areas: FloorArea[],
  tables: FloorTable[],
  tableId: string | null,
  x: number,
  y: number,
) {
  const area = areaAtCell(areas, x, y);
  if (!area) return false;
  return !tables.some((t) => t.id !== tableId && t.floor_x === x && t.floor_y === y);
}

function statusClass(status: string) {
  if (status === "FREE") return "is-free";
  if (status === "BILLING") return "is-bill";
  return "is-busy";
}

function statusLabel(status: string) {
  if (status === "FREE") return "Free";
  if (status === "BILLING") return "Bill";
  if (status === "OCCUPIED") return "Busy";
  return status;
}

export function areaAtCell(areas: FloorArea[], x: number, y: number) {
  return (
    areas.find(
      (a) => x >= a.layout_x && x < a.layout_x + a.layout_w && y >= a.layout_y && y < a.layout_y + a.layout_h,
    ) ?? null
  );
}

export function tableAtCell(tables: FloorTable[], x: number, y: number) {
  return tables.find((t) => t.floor_x === x && t.floor_y === y) ?? null;
}

export function landmarkPct(floor: RestaurantFloor | null | undefined, kind: LandmarkPick) {
  if (!floor) return null;
  const left = floor[`${kind}_left_pct` as const];
  const top = floor[`${kind}_top_pct` as const];
  if (left != null && top != null) return { left, top };
  const x = floor[`${kind}_x` as const];
  const y = floor[`${kind}_y` as const];
  if (x != null && y != null) {
    return { left: ((x + 0.5) / FLOOR_COLS) * 100, top: ((y + 0.5) / FLOOR_ROWS) * 100 };
  }
  return null;
}

export function pointerToPct(floorEl: HTMLElement, clientX: number, clientY: number) {
  const rect = floorEl.getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) return null;
  const left = Math.min(98, Math.max(2, ((clientX - rect.left) / rect.width) * 100));
  const top = Math.min(98, Math.max(2, ((clientY - rect.top) / rect.height) * 100));
  return { left, top };
}

export function landmarkAtCell(floor: RestaurantFloor | null | undefined, x: number, y: number) {
  if (!floor) return null;
  for (const kind of ["entrance", "billing"] as const) {
    const pos = landmarkPct(floor, kind);
    if (!pos) continue;
    const gx = Math.min(FLOOR_COLS - 1, Math.max(0, Math.floor((pos.left / 100) * FLOOR_COLS)));
    const gy = Math.min(FLOOR_ROWS - 1, Math.max(0, Math.floor((pos.top / 100) * FLOOR_ROWS)));
    if (gx === x && gy === y) return kind;
  }
  return null;
}

export function nextTableName(_areaId: string, tables: FloorTable[]) {
  const names = new Set(tables.map((t) => t.name.toLowerCase()));
  let maxN = 0;
  for (const table of tables) {
    const match = /^t(\d+)$/i.exec(table.name.trim());
    if (match) maxN = Math.max(maxN, Number(match[1]));
  }
  let n = maxN + 1;
  while (names.has(`t${n}`.toLowerCase())) n += 1;
  return `T${n}`;
}

export function firstFreeCellInArea(area: FloorArea, tables: FloorTable[]) {
  for (let y = area.layout_y; y < area.layout_y + area.layout_h; y += 1) {
    for (let x = area.layout_x; x < area.layout_x + area.layout_w; x += 1) {
      if (!tables.some((t) => t.floor_x === x && t.floor_y === y)) return { x, y };
    }
  }
  return null;
}

export function findAreaOriginSpot(areas: FloorArea[]) {
  for (let y = 0; y <= FLOOR_ROWS - 4; y += 1) {
    for (let x = 0; x <= FLOOR_COLS - 5; x += 1) {
      const clash = areas.some(
        (a) =>
          _areasOverlap(x, y, 5, 4, a.layout_x, a.layout_y, a.layout_w, a.layout_h),
      );
      if (!clash) return { layout_x: x, layout_y: y, layout_w: 5, layout_h: 4 };
    }
  }
  return { layout_x: 0, layout_y: 0, layout_w: 5, layout_h: 4 };
}

function _areasOverlap(x1: number, y1: number, w1: number, h1: number, x2: number, y2: number, w2: number, h2: number) {
  return x1 < x2 + w2 && x1 + w1 > x2 && y1 < y2 + h2 && y1 + h1 > y2;
}

export function canPlaceAreaAt(
  areas: FloorArea[],
  areaId: string,
  x: number,
  y: number,
  w: number,
  h: number,
) {
  if (x + w > FLOOR_COLS || y + h > FLOOR_ROWS) return false;
  return !areas.some(
    (a) =>
      a.id !== areaId &&
      _areasOverlap(x, y, w, h, a.layout_x, a.layout_y, a.layout_w, a.layout_h),
  );
}

export function findAreaOriginForCell(
  areas: FloorArea[],
  areaId: string,
  w: number,
  h: number,
  cx: number,
  cy: number,
) {
  const current = areas.find((a) => a.id === areaId);
  let best: { x: number; y: number } | null = null;
  let bestDist = Infinity;

  for (let oy = Math.max(0, cy - h + 1); oy <= Math.min(cy, FLOOR_ROWS - h); oy += 1) {
    for (let ox = Math.max(0, cx - w + 1); ox <= Math.min(cx, FLOOR_COLS - w); ox += 1) {
      if (!canPlaceAreaAt(areas, areaId, ox, oy, w, h)) continue;
      const dist = current
        ? Math.abs(ox - current.layout_x) + Math.abs(oy - current.layout_y)
        : 0;
      if (dist < bestDist) {
        bestDist = dist;
        best = { x: ox, y: oy };
      }
    }
  }
  return best;
}

type ResizeCorner = "nw" | "ne" | "sw" | "se";

export function areaBoundsFromCorner(
  area: FloorArea,
  corner: ResizeCorner,
  cellX: number,
  cellY: number,
): Pick<FloorArea, "layout_x" | "layout_y" | "layout_w" | "layout_h"> | null {
  const right = area.layout_x + area.layout_w;
  const bottom = area.layout_y + area.layout_h;
  let x = area.layout_x;
  let y = area.layout_y;
  let w = area.layout_w;
  let h = area.layout_h;

  if (corner === "se") {
    w = cellX - area.layout_x + 1;
    h = cellY - area.layout_y + 1;
  } else if (corner === "nw") {
    x = cellX;
    y = cellY;
    w = right - cellX;
    h = bottom - cellY;
  } else if (corner === "ne") {
    y = cellY;
    w = cellX - area.layout_x + 1;
    h = bottom - cellY;
  } else {
    x = cellX;
    w = right - cellX;
    h = cellY - area.layout_y + 1;
  }

  if (w < AREA_MIN_W || h < AREA_MIN_H) return null;
  if (x < 0 || y < 0 || x + w > FLOOR_COLS || y + h > FLOOR_ROWS) return null;
  return { layout_x: x, layout_y: y, layout_w: w, layout_h: h };
}

function pointerToCell(floorEl: HTMLElement, clientX: number, clientY: number) {
  const rect = floorEl.getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) return null;
  const x = Math.min(FLOOR_COLS - 1, Math.max(0, Math.floor(((clientX - rect.left) / rect.width) * FLOOR_COLS)));
  const y = Math.min(FLOOR_ROWS - 1, Math.max(0, Math.floor(((clientY - rect.top) / rect.height) * FLOOR_ROWS)));
  return { x, y };
}

function cellInArea(origin: { x: number; y: number }, w: number, h: number, cx: number, cy: number) {
  return cx >= origin.x && cx < origin.x + w && cy >= origin.y && cy < origin.y + h;
}

export function FloorDesigner({
  areas,
  tables,
  mode,
  floor,
  rotated = false,
  selectedAreaId,
  selectedTableId,
  movingTableId,
  movingAreaId,
  landmarkPick,
  onAreaClick,
  onAreaRemove,
  onAreaMove,
  onAreaResize,
  onAreaRename,
  onCellClick,
  onTableClick,
  onTableMove,
  onTableRemove,
  selectableStatuses,
  canSelectTable,
  selectedTableIds,
  onModeChange,
  tablesNavDisabled,
  onLandmarkPlace,
  onLandmarkMove,
}: FloorDesignerProps) {
  const floorTitle = floor?.name ?? "Restaurant floor";
  const floorRef = useRef<HTMLDivElement>(null);
  const stageRef = useRef<HTMLDivElement>(null);
  const suppressClickRef = useRef(false);
  const [zoom, setZoom] = useState(1);
  const [dragAreaId, setDragAreaId] = useState<string | null>(null);
  const [dragTableId, setDragTableId] = useState<string | null>(null);
  const [hoverCell, setHoverCell] = useState<{ x: number; y: number } | null>(null);
  const [tableHoverCell, setTableHoverCell] = useState<{ x: number; y: number } | null>(null);
  const [renameDraft, setRenameDraft] = useState("");
  const [dragLandmark, setDragLandmark] = useState<LandmarkPick | null>(null);
  const [landmarkPreviewPct, setLandmarkPreviewPct] = useState<{ left: number; top: number } | null>(null);
  const [resizeAreaId, setResizeAreaId] = useState<string | null>(null);
  const [resizeCorner, setResizeCorner] = useState<ResizeCorner | null>(null);
  const [resizePreview, setResizePreview] = useState<Pick<FloorArea, "layout_x" | "layout_y" | "layout_w" | "layout_h"> | null>(null);

  const previewMoveId = movingAreaId || dragAreaId;
  const areaToMove = previewMoveId ? areas.find((a) => a.id === previewMoveId) : null;
  const showFloorCells = mode === "zones" && !!previewMoveId;
  const previewOrigin =
    areaToMove && hoverCell
      ? findAreaOriginForCell(
          areas,
          areaToMove.id,
          areaToMove.layout_w,
          areaToMove.layout_h,
          hoverCell.x,
          hoverCell.y,
        )
      : null;

  const updateHoverFromPointer = useCallback(
    (clientX: number, clientY: number) => {
      if (!floorRef.current || !previewMoveId) return;
      const cell = pointerToCell(floorRef.current, clientX, clientY);
      if (cell) setHoverCell(cell);
    },
    [previewMoveId],
  );

  const clampZoom = useCallback((value: number) => {
    return Math.min(FLOOR_ZOOM_MAX, Math.max(FLOOR_ZOOM_MIN, value));
  }, []);

  useEffect(() => {
    const el = stageRef.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      if (!e.ctrlKey && !e.metaKey) return;
      e.preventDefault();
      setZoom((z) => clampZoom(z + (e.deltaY > 0 ? -FLOOR_ZOOM_STEP : FLOOR_ZOOM_STEP)));
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, [clampZoom]);

  const finishAreaMove = useCallback(() => {
    if (dragAreaId) suppressClickRef.current = true;

    if (areaToMove && previewOrigin && onAreaMove) {
      const moved =
        previewOrigin.x !== areaToMove.layout_x || previewOrigin.y !== areaToMove.layout_y;
      if (moved) onAreaMove(areaToMove, previewOrigin.x, previewOrigin.y);
    }
    setDragAreaId(null);
    setHoverCell(null);
  }, [dragAreaId, areaToMove, previewOrigin, onAreaMove]);

  useEffect(() => {
    if (!dragAreaId) return;

    const onMove = (e: PointerEvent) => updateHoverFromPointer(e.clientX, e.clientY);
    const onUp = () => {
      finishAreaMove();
    };

    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onUp);
    return () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onUp);
    };
  }, [dragAreaId, finishAreaMove, updateHoverFromPointer]);

  const finishTableMove = useCallback(() => {
    if (dragTableId && tableHoverCell && onTableMove) {
      const table = tables.find((t) => t.id === dragTableId);
      const area = areaAtCell(areas, tableHoverCell.x, tableHoverCell.y);
      if (
        table &&
        area &&
        canPlaceTableAt(areas, tables, dragTableId, tableHoverCell.x, tableHoverCell.y) &&
        (tableHoverCell.x !== table.floor_x || tableHoverCell.y !== table.floor_y)
      ) {
        suppressClickRef.current = true;
        onTableMove(table, tableHoverCell.x, tableHoverCell.y, area);
      }
    }
    setDragTableId(null);
    setTableHoverCell(null);
  }, [dragTableId, tableHoverCell, tables, areas, onTableMove]);

  useEffect(() => {
    if (mode !== "zones" || !selectedAreaId) {
      setRenameDraft("");
      return;
    }
    const area = areas.find((a) => a.id === selectedAreaId);
    setRenameDraft(area?.name ?? "");
  }, [mode, selectedAreaId, areas]);

  function commitAreaRename(area: FloorArea) {
    const trimmed = renameDraft.trim();
    if (!trimmed || trimmed === area.name) {
      setRenameDraft(area.name);
      return;
    }
    onAreaRename?.(area, trimmed);
  }

  useEffect(() => {
    if (!dragTableId) return;

    const onMove = (e: PointerEvent) => {
      if (!floorRef.current) return;
      const cell = pointerToCell(floorRef.current, e.clientX, e.clientY);
      if (cell) setTableHoverCell(cell);
    };
    const onUp = () => finishTableMove();

    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onUp);
    return () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onUp);
    };
  }, [dragTableId, finishTableMove]);

  const finishLandmarkMove = useCallback(() => {
    if (dragLandmark && landmarkPreviewPct && onLandmarkMove) {
      const current = landmarkPct(floor, dragLandmark);
      const moved =
        !current ||
        Math.abs(current.left - landmarkPreviewPct.left) > 0.2 ||
        Math.abs(current.top - landmarkPreviewPct.top) > 0.2;
      if (moved) {
        suppressClickRef.current = true;
        onLandmarkMove(dragLandmark, landmarkPreviewPct.left, landmarkPreviewPct.top);
      }
    }
    setDragLandmark(null);
    setLandmarkPreviewPct(null);
  }, [dragLandmark, landmarkPreviewPct, floor, onLandmarkMove]);

  useEffect(() => {
    if (!dragLandmark) return;

    const onMove = (e: PointerEvent) => {
      if (!floorRef.current) return;
      const pct = pointerToPct(floorRef.current, e.clientX, e.clientY);
      if (pct) setLandmarkPreviewPct(pct);
    };
    const onUp = () => finishLandmarkMove();

    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onUp);
    return () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onUp);
    };
  }, [dragLandmark, finishLandmarkMove]);

  const finishAreaResize = useCallback(() => {
    if (resizeAreaId && resizePreview && onAreaResize) {
      const area = areas.find((a) => a.id === resizeAreaId);
      if (
        area &&
        canPlaceAreaAt(
          areas,
          area.id,
          resizePreview.layout_x,
          resizePreview.layout_y,
          resizePreview.layout_w,
          resizePreview.layout_h,
        ) &&
        (resizePreview.layout_x !== area.layout_x ||
          resizePreview.layout_y !== area.layout_y ||
          resizePreview.layout_w !== area.layout_w ||
          resizePreview.layout_h !== area.layout_h)
      ) {
        suppressClickRef.current = true;
        onAreaResize(area, resizePreview);
      }
    }
    setResizeAreaId(null);
    setResizeCorner(null);
    setResizePreview(null);
  }, [resizeAreaId, resizePreview, areas, onAreaResize]);

  useEffect(() => {
    if (!resizeAreaId || !resizeCorner) return;

    const area = areas.find((a) => a.id === resizeAreaId);
    if (!area) return;

    const onMove = (e: PointerEvent) => {
      if (!floorRef.current) return;
      const cell = pointerToCell(floorRef.current, e.clientX, e.clientY);
      if (!cell) return;
      const bounds = areaBoundsFromCorner(area, resizeCorner, cell.x, cell.y);
      if (
        bounds &&
        canPlaceAreaAt(areas, area.id, bounds.layout_x, bounds.layout_y, bounds.layout_w, bounds.layout_h)
      ) {
        setResizePreview(bounds);
      }
    };
    const onUp = () => finishAreaResize();

    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onUp);
    return () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onUp);
    };
  }, [resizeAreaId, resizeCorner, areas, finishAreaResize]);

  function handleZoneClick(e: React.MouseEvent, area: FloorArea) {
    if (mode === "zones") {
      if (suppressClickRef.current) {
        suppressClickRef.current = false;
        return;
      }
      onAreaClick?.(area);
      return;
    }
    if (mode !== "tables" || !floorRef.current) return;
    const cell = pointerToCell(floorRef.current, e.clientX, e.clientY);
    if (!cell) return;
    const cellArea = areaAtCell(areas, cell.x, cell.y);
    if (cellArea?.id !== area.id) return;
    if (tableAtCell(tables, cell.x, cell.y)) return;
    onCellClick?.(cell.x, cell.y, area);
  }

  function handleFloorClick(e: React.MouseEvent) {
    if (mode !== "plan" || !landmarkPick || !floorRef.current || !onLandmarkPlace) return;
    if ((e.target as HTMLElement).closest(".fp-landmark")) return;
    if (suppressClickRef.current) {
      suppressClickRef.current = false;
      return;
    }
    const pct = pointerToPct(floorRef.current, e.clientX, e.clientY);
    if (pct) onLandmarkPlace(landmarkPick, pct.left, pct.top);
  }

  function renderLandmark(kind: LandmarkPick) {
    const stored = landmarkPct(floor, kind);
    if (!stored && !(dragLandmark === kind && landmarkPreviewPct)) return null;
    const pos = dragLandmark === kind && landmarkPreviewPct ? landmarkPreviewPct : stored;
    if (!pos) return null;
    const canDrag = mode === "plan" && !!onLandmarkMove;
    const isDragging = dragLandmark === kind;
    return (
      <div
        key={kind}
        className={[
          "fp-landmark",
          kind === "entrance" ? "fp-landmark-entrance" : "fp-landmark-billing",
          mode === "plan" && landmarkPick === kind ? " is-picking" : "",
          canDrag ? " is-draggable" : "",
          isDragging ? " is-dragging" : "",
        ]
          .filter(Boolean)
          .join(" ")}
        style={{ left: `${pos.left}%`, top: `${pos.top}%` }}
        onPointerDown={
          canDrag
            ? (e) => {
                e.preventDefault();
                e.stopPropagation();
                setDragLandmark(kind);
                setLandmarkPreviewPct(pos);
              }
            : undefined
        }
      >
        <span className="fp-landmark-icon-wrap">
          <span className="material-symbols-outlined">{kind === "entrance" ? "door_front" : "point_of_sale"}</span>
        </span>
        <span className="fp-landmark-label">{kind === "entrance" ? "Entrance" : "Billing"}</span>
      </div>
    );
  }

  return (
    <div className={`fp-floor-wrap${rotated ? " is-rotated" : ""}`}>
      {onModeChange ? (
        <nav className="fp-floor-step-nav" aria-label="Floor setup steps">
          <button
            type="button"
            className={`fp-floor-step-nav-btn${mode === "plan" ? " is-active" : ""}`}
            onClick={() => onModeChange("plan")}
          >
            <span className="material-symbols-outlined">map</span>
            Floor
          </button>
          <button
            type="button"
            className={`fp-floor-step-nav-btn${mode === "zones" ? " is-active" : ""}`}
            onClick={() => onModeChange("zones")}
          >
            <span className="material-symbols-outlined">crop_free</span>
            Areas
          </button>
          <button
            type="button"
            className={`fp-floor-step-nav-btn${mode === "tables" ? " is-active" : ""}`}
            onClick={() => onModeChange("tables")}
            disabled={tablesNavDisabled}
          >
            <span className="material-symbols-outlined">table_restaurant</span>
            Tables
          </button>
          <button
            type="button"
            className={`fp-floor-step-nav-btn${mode === "live" ? " is-active" : ""}`}
            onClick={() => onModeChange("live")}
          >
            <span className="material-symbols-outlined">visibility</span>
            Live
          </button>
        </nav>
      ) : null}
      <div className="fp-floor-compass">
        <span className="fp-compass-n">{floorTitle}</span>
        <span className="fp-compass-hint">Top-down view — entrance & billing help you orient tables</span>
      </div>
      <div className="fp-floor-legend">
        <span className="fp-legend-item fp-legend-entrance">
          <span className="material-symbols-outlined">door_front</span>
          Entrance
          {floor?.entrance_x != null ? " · placed" : ""}
        </span>
        <span className="fp-legend-item fp-legend-billing">
          <span className="material-symbols-outlined">point_of_sale</span>
          Billing
          {floor?.billing_x != null ? " · placed" : ""}
        </span>
      </div>
      <div className={`fp-floor-stage${zoom !== 1 ? " is-zoomed" : ""}`} ref={stageRef}>
        <div className="fp-floor-zoom-controls" aria-label="Floor zoom">
          <button
            type="button"
            className="fp-floor-zoom-btn"
            aria-label="Zoom out"
            disabled={zoom <= FLOOR_ZOOM_MIN}
            onClick={() => setZoom((z) => clampZoom(z - FLOOR_ZOOM_STEP))}
          >
            <span className="material-symbols-outlined">remove</span>
          </button>
          <span className="fp-floor-zoom-label">{Math.round(zoom * 100)}%</span>
          <button
            type="button"
            className="fp-floor-zoom-btn"
            aria-label="Zoom in"
            disabled={zoom >= FLOOR_ZOOM_MAX}
            onClick={() => setZoom((z) => clampZoom(z + FLOOR_ZOOM_STEP))}
          >
            <span className="material-symbols-outlined">add</span>
          </button>
          <button
            type="button"
            className="fp-floor-zoom-btn fp-floor-zoom-reset"
            aria-label="Reset zoom"
            disabled={zoom === 1}
            onClick={() => setZoom(1)}
          >
            <span className="material-symbols-outlined">fit_screen</span>
          </button>
        </div>
        <div className="fp-floor-zoom-pad" style={{ "--fp-zoom": zoom } as CSSProperties}>
      <div
        ref={floorRef}
        className={[
          "fp-floor",
          `fp-floor--${mode}`,
          previewMoveId ? " is-area-moving" : "",
          dragTableId || movingTableId ? " is-table-moving" : "",
          mode === "plan" && landmarkPick ? " is-landmark-picking" : "",
        ]
          .filter(Boolean)
          .join(" ")}
        style={{
          gridTemplateColumns: `repeat(${FLOOR_COLS}, minmax(0, 1fr))`,
          gridTemplateRows: `repeat(${FLOOR_ROWS}, minmax(0, 1fr))`,
        }}
        onClick={handleFloorClick}
      >
        {areas.map((area, index) => {
          const canRemove = mode === "zones" && !!onAreaRemove;
          const canDrag = mode === "zones" && !!onAreaMove && (movingAreaId === area.id || selectedAreaId === area.id);
          const canResize = mode === "zones" && !!onAreaResize && selectedAreaId === area.id;
          const isDragging = dragAreaId === area.id;
          const isResizing = resizeAreaId === area.id;
          const layout =
            isResizing && resizePreview
              ? resizePreview
              : {
                  layout_x: area.layout_x,
                  layout_y: area.layout_y,
                  layout_w: area.layout_w,
                  layout_h: area.layout_h,
                };
          return (
          <div
            key={area.id}
            className={[
              "fp-zone",
              ZONE_COLORS[index % ZONE_COLORS.length],
              selectedAreaId === area.id ? "is-selected" : "",
              movingAreaId === area.id || isDragging ? "is-moving" : "",
              mode === "zones" || mode === "tables" ? "is-editable" : "",
              canRemove ? "is-removable" : "",
              canDrag ? "is-draggable" : "",
              isDragging ? "is-dragging" : "",
              isResizing ? "is-resizing" : "",
            ]
              .filter(Boolean)
              .join(" ")}
            style={{
              gridColumn: `${layout.layout_x + 1} / span ${layout.layout_w}`,
              gridRow: `${layout.layout_y + 1} / span ${layout.layout_h}`,
            }}
            onClick={(e) => handleZoneClick(e, area)}
            onPointerDown={
              canDrag
                ? (e) => {
                    if ((e.target as HTMLElement).closest(".fp-zone-remove, .fp-zone-resize")) return;
                    e.preventDefault();
                    setDragAreaId(area.id);
                    setHoverCell({ x: area.layout_x, y: area.layout_y });
                    updateHoverFromPointer(e.clientX, e.clientY);
                  }
                : undefined
            }
            role={mode === "zones" ? "button" : undefined}
            tabIndex={mode === "zones" ? 0 : undefined}
          >
            <div className="fp-zone-label-top">
              {mode === "zones" && selectedAreaId === area.id && onAreaRename ? (
                <input
                  type="text"
                  className="fp-zone-label-input"
                  value={renameDraft}
                  aria-label="Area name"
                  onClick={(e) => e.stopPropagation()}
                  onPointerDown={(e) => e.stopPropagation()}
                  onChange={(e) => setRenameDraft(e.target.value)}
                  onBlur={() => commitAreaRename(area)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      e.preventDefault();
                      (e.target as HTMLInputElement).blur();
                    }
                    if (e.key === "Escape") {
                      e.preventDefault();
                      setRenameDraft(area.name);
                      (e.target as HTMLInputElement).blur();
                    }
                  }}
                />
              ) : (
                <span className="fp-zone-label">{area.name}</span>
              )}
              {mode === "zones" ? (
                <span className="fp-zone-meta">
                  {tables.filter((t) => t.area_id === area.id).length} tables
                </span>
              ) : null}
            </div>
            {canRemove ? (
              <button
                type="button"
                className="fp-zone-remove"
                title="Remove area"
                aria-label={`Remove ${area.name}`}
                onClick={(e) => {
                  e.stopPropagation();
                  onAreaRemove?.(area);
                }}
              >
                <span className="material-symbols-outlined">close</span>
              </button>
            ) : null}
            {canResize ? (
              (["nw", "ne", "sw", "se"] as const).map((corner) => (
                <span
                  key={corner}
                  className={`fp-zone-resize fp-zone-resize-${corner}`}
                  role="presentation"
                  onPointerDown={(e) => {
                    e.preventDefault();
                    e.stopPropagation();
                    setResizeAreaId(area.id);
                    setResizeCorner(corner);
                    setResizePreview({
                      layout_x: area.layout_x,
                      layout_y: area.layout_y,
                      layout_w: area.layout_w,
                      layout_h: area.layout_h,
                    });
                  }}
                />
              ))
            ) : null}
          </div>
        );})}

        {Array.from({ length: FLOOR_COLS * FLOOR_ROWS }, (_, index) => {
          const x = index % FLOOR_COLS;
          const y = Math.floor(index / FLOOR_COLS);
          if (!showFloorCells) return null;
          if (tableAtCell(tables, x, y)) return null;
          if (landmarkAtCell(floor, x, y)) return null;

          const area = areaAtCell(areas, x, y);
          if (area && (mode === "zones" || mode === "tables" || mode === "live" || mode === "select")) {
            return null;
          }

          const inPreview =
            !!previewOrigin &&
            !!areaToMove &&
            cellInArea(previewOrigin, areaToMove.layout_w, areaToMove.layout_h, x, y);

          return (
            <button
              key={`cell-${x}-${y}`}
              type="button"
              className={[
                "fp-floor-cell",
                inPreview ? "is-zone-preview" : "",
              ]
                .filter(Boolean)
                .join(" ")}
              style={{ gridColumn: x + 1, gridRow: y + 1 }}
              onMouseEnter={previewMoveId ? () => setHoverCell({ x, y }) : undefined}
              onClick={() => {
                if (suppressClickRef.current) {
                  suppressClickRef.current = false;
                  return;
                }
                if (previewMoveId && areaToMove && onAreaMove) {
                  const origin = findAreaOriginForCell(
                    areas,
                    areaToMove.id,
                    areaToMove.layout_w,
                    areaToMove.layout_h,
                    x,
                    y,
                  );
                  if (origin) onAreaMove(areaToMove, origin.x, origin.y);
                  setDragAreaId(null);
                  setHoverCell(null);
                  return;
                }
                onCellClick?.(x, y, area);
              }}
            >
            </button>
          );
        })}

        {previewOrigin && areaToMove ? (
          <div
            className="fp-zone fp-zone-preview"
            style={{
              gridColumn: `${previewOrigin.x + 1} / span ${areaToMove.layout_w}`,
              gridRow: `${previewOrigin.y + 1} / span ${areaToMove.layout_h}`,
            }}
          >
            <div className="fp-zone-header">
              <span className="fp-zone-label">{areaToMove.name}</span>
            </div>
          </div>
        ) : null}

        <div className="fp-landmark-layer" aria-hidden={false}>
          {renderLandmark("entrance")}
          {renderLandmark("billing")}
        </div>

        {tables.map((table) => {
          const selectable =
            mode === "select" &&
            (canSelectTable
              ? canSelectTable(table)
              : !selectableStatuses || selectableStatuses.includes(table.status));
          const disabled = mode === "select" && !selectable;
          const isGroupSelected =
            selectedTableIds?.includes(table.id) ||
            selectedTableId === table.id;
          const groupBadge =
            table.group_kind === "FAMILY" || table.group_kind === "COMBINED"
              ? table.group_name
              : table.is_shareable || table.group_kind === "SHARED"
                ? "Shared"
                : null;
          const canRemove = mode === "tables" && !!onTableRemove;
          const canDrag = mode === "tables" && !!onTableMove;
          const isDragging = dragTableId === table.id;
          const dragCell =
            isDragging && tableHoverCell && canPlaceTableAt(areas, tables, table.id, tableHoverCell.x, tableHoverCell.y)
              ? tableHoverCell
              : null;
          const previewX = dragCell?.x ?? table.floor_x;
          const previewY = dragCell?.y ?? table.floor_y;
          return (
            <button
              key={table.id}
              type="button"
              className={[
                "fp-table fp-table-on-floor",
                statusClass(table.status),
                isGroupSelected || movingTableId === table.id ? "is-selected" : "",
                table.group_id ? "has-group" : "",
                table.is_shareable || table.group_kind === "SHARED" ? "is-shareable" : "",
                movingTableId === table.id || isDragging ? "is-moving" : "",
                disabled ? "is-disabled" : "",
                canRemove ? "is-removable" : "",
                canDrag ? "is-draggable" : "",
                isDragging ? "is-dragging" : "",
              ]
                .filter(Boolean)
                .join(" ")}
              style={{
                gridColumn: previewX + 1,
                gridRow: previewY + 1,
              }}
              disabled={disabled}
              aria-pressed={mode === "select" ? isGroupSelected : undefined}
              title={`${table.name} · ${table.seats} seats · ${statusLabel(table.status)}${groupBadge ? ` · ${groupBadge}` : ""}`}
              onPointerDown={
                canDrag
                  ? (e) => {
                      if ((e.target as HTMLElement).closest(".fp-table-remove")) return;
                      e.preventDefault();
                      e.stopPropagation();
                      setDragTableId(table.id);
                      setTableHoverCell({ x: table.floor_x, y: table.floor_y });
                    }
                  : undefined
              }
              onClick={(e) => {
                e.stopPropagation();
                if (suppressClickRef.current) {
                  suppressClickRef.current = false;
                  return;
                }
                onTableClick?.(table);
              }}
            >
              {canRemove ? (
                <span
                  role="button"
                  tabIndex={0}
                  className="fp-table-remove"
                  title="Remove table"
                  aria-label={`Remove ${table.name}`}
                  onClick={(e) => {
                    e.stopPropagation();
                    onTableRemove(table);
                  }}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      e.stopPropagation();
                      onTableRemove(table);
                    }
                  }}
                >
                  <span className="material-symbols-outlined">close</span>
                </span>
              ) : null}
              {mode === "select" ? (
                <span className="fp-table-icon-wrap">
                  {isGroupSelected ? (
                    <span className="fp-table-selected-mark" aria-hidden="true">
                      <span className="material-symbols-outlined">check_circle</span>
                    </span>
                  ) : null}
                  <FloorTableIcon
                    name={table.name}
                    seats={table.seats}
                    status={table.status}
                    hideInnerLabel
                  />
                </span>
              ) : (
                <span className="fp-table-icon-wrap">
                  <FloorTableIcon
                    name={table.name}
                    seats={table.seats}
                    status={table.status}
                  />
                </span>
              )}
              {groupBadge && mode !== "select" ? (
                <span className="fp-table-group-badge">{groupBadge}</span>
              ) : null}
              {mode === "select" ? (
                <span className="fp-table-caption">
                  <strong>{table.name}</strong>
                  <span>
                    {table.seats} seats
                    {groupBadge ? ` · ${groupBadge}` : ""}
                  </span>
                </span>
              ) : (
                <span className="fp-table-meta">{statusLabel(table.status)}</span>
              )}
            </button>
          );
        })}
      </div>
        </div>
      </div>
    </div>
  );
}
