"use client";

import "@/styles/floor-plan.css";

export const FLOOR_COLS = 6;
export const FLOOR_ROWS = 5;

export type FloorArea = {
  id: string;
  name: string;
  sort_order: number;
  table_count?: number;
};

export type FloorTable = {
  id: string;
  name: string;
  seats: number;
  status: string;
  area_id: string | null;
  area_name?: string | null;
  pos_x: number;
  pos_y: number;
};

type FloorPlanProps = {
  areas: FloorArea[];
  tables: FloorTable[];
  mode: "edit" | "select";
  focusAreaId?: string;
  showLegend?: boolean;
  showHint?: boolean;
  largeCells?: boolean;
  selectedId?: string;
  movingId?: string;
  onSelectTable?: (table: FloorTable) => void;
  onCellClick?: (areaId: string, x: number, y: number) => void;
  selectableStatuses?: string[];
};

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

export function FloorPlan({
  areas,
  tables,
  mode,
  focusAreaId,
  showLegend = true,
  showHint = false,
  largeCells = false,
  selectedId,
  movingId,
  onSelectTable,
  onCellClick,
  selectableStatuses,
}: FloorPlanProps) {
  if (!areas.length) {
    return <p className="fp-empty-area">Add a dining area to start placing tables on the floor plan.</p>;
  }

  const visibleAreas = focusAreaId ? areas.filter((a) => a.id === focusAreaId) : areas;

  return (
    <div className={`fp-root${largeCells ? " is-large" : ""}`}>
      {mode === "edit" && showHint ? (
        <p className="fp-edit-hint">
          Tap any empty <strong>+</strong> spot to add a table. Tap a table, then tap another spot to move it.
        </p>
      ) : null}

      {showLegend ? (
        <div className="fp-legend">
          <span className="fp-legend-item">
            <span className="fp-legend-swatch is-free" /> Free
          </span>
          <span className="fp-legend-item">
            <span className="fp-legend-swatch is-busy" /> Seated
          </span>
          <span className="fp-legend-item">
            <span className="fp-legend-swatch is-bill" /> Billing
          </span>
        </div>
      ) : null}

      {visibleAreas.map((area) => {
        const areaTables = tables.filter((t) => t.area_id === area.id);
        return (
          <section key={area.id} className="fp-area">
            <div className="fp-area-head">
              <h3>{area.name}</h3>
              <span>{areaTables.length} table{areaTables.length === 1 ? "" : "s"}</span>
            </div>
            <div className="fp-grid">
              {Array.from({ length: FLOOR_ROWS * FLOOR_COLS }, (_, index) => {
                const x = index % FLOOR_COLS;
                const y = Math.floor(index / FLOOR_COLS);
                const table = areaTables.find((t) => t.pos_x === x && t.pos_y === y);
                const isMoving = Boolean(movingId);
                const emptyClickable = mode === "edit" && !table;
                const cellClass = [
                  "fp-cell",
                  emptyClickable && movingId ? "is-drop-target" : "",
                  emptyClickable && !movingId ? "is-add-slot" : "",
                ]
                  .filter(Boolean)
                  .join(" ");

                if (table) {
                  const selectable =
                    mode === "select" &&
                    (!selectableStatuses || selectableStatuses.includes(table.status));
                  const disabled = mode === "select" && !selectable;
                  return (
                    <div key={`${area.id}-${x}-${y}`} className="fp-cell">
                      <button
                        type="button"
                        className={[
                          "fp-table",
                          statusClass(table.status),
                          selectedId === table.id ? "is-selected" : "",
                          movingId === table.id ? "is-moving" : "",
                          disabled ? "is-disabled" : "",
                        ]
                          .filter(Boolean)
                          .join(" ")}
                        disabled={disabled}
                        onClick={() => onSelectTable?.(table)}
                      >
                        <strong>{table.name}</strong>
                        <small>
                          {table.seats} seats · {statusLabel(table.status)}
                        </small>
                      </button>
                    </div>
                  );
                }

                return (
                  <button
                    key={`${area.id}-${x}-${y}`}
                    type="button"
                    className={cellClass}
                    aria-label={`Add table row ${y + 1} column ${x + 1}`}
                    disabled={mode !== "edit"}
                    onClick={() => onCellClick?.(area.id, x, y)}
                  >
                    {emptyClickable && !movingId ? (
                      <span className="fp-add-icon material-symbols-outlined">add</span>
                    ) : null}
                  </button>
                );
              })}
            </div>
          </section>
        );
      })}
    </div>
  );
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

export function firstFreeCell(areaId: string, tables: FloorTable[]) {
  for (let y = 0; y < FLOOR_ROWS; y += 1) {
    for (let x = 0; x < FLOOR_COLS; x += 1) {
      const taken = tables.some((t) => t.area_id === areaId && t.pos_x === x && t.pos_y === y);
      if (!taken) return { x, y };
    }
  }
  return null;
}
