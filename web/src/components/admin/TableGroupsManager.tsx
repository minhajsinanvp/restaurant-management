"use client";

import { FormEvent, useEffect, useMemo, useState } from "react";
import { Offcanvas } from "@/components/admin/Offcanvas";
import { apiFetch, unwrapList, type Paginated } from "@/lib/api";
import type { FloorTable } from "@/components/admin/FloorDesigner";
import { useAppNotice } from "@/components/ui/useAppNotice";

export type TableGroupKind = "SHARED" | "FAMILY" | "COMBINED";

export type TableGroup = {
  id: string;
  name: string;
  kind: TableGroupKind;
  primary_table_id: string | null;
  total_seats: number;
  tables: {
    id: string;
    name: string;
    seats: number;
    status: string;
    area_name?: string | null;
    is_shareable: boolean;
  }[];
};

const KIND_LABELS: Record<TableGroupKind, string> = {
  SHARED: "Shared seating",
  FAMILY: "Family group",
  COMBINED: "Combined tables",
};

const KIND_HINTS: Record<TableGroupKind, string> = {
  SHARED: "One table where multiple parties can order separately.",
  FAMILY: "Several tables billed together as one party (e.g. family).",
  COMBINED: "Merged tables for a large group — same billing as family.",
};

type Props = {
  tables: FloorTable[];
  onChanged: () => void;
};

export function TableGroupsManager({ tables, onChanged }: Props) {
  const [groups, setGroups] = useState<TableGroup[]>([]);
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState<TableGroup | null>(null);
  const [form, setForm] = useState({
    name: "",
    kind: "FAMILY" as TableGroupKind,
    tableIds: [] as string[],
  });
  const { alert, confirm, dialog } = useAppNotice();

  async function loadGroups() {
    const data = await apiFetch<Paginated<TableGroup> | TableGroup[]>("/table-groups/");
    setGroups(unwrapList(data));
  }

  useEffect(() => {
    loadGroups();
  }, [tables]);

  const ungroupedTables = useMemo(
    () => tables.filter((t) => !t.group_id && t.status === "FREE"),
    [tables],
  );

  function openCreate(kind: TableGroupKind = "FAMILY") {
    setEditing(null);
    setForm({ name: "", kind, tableIds: [] });
    setOpen(true);
  }

  function openEdit(group: TableGroup) {
    setEditing(group);
    setForm({
      name: group.name,
      kind: group.kind,
      tableIds: group.tables.map((t) => t.id),
    });
    setOpen(true);
  }

  async function submitGroup(e: FormEvent) {
    e.preventDefault();
    const name = form.name.trim();
    if (!name || !form.tableIds.length) return;
    if (form.kind === "SHARED" && form.tableIds.length !== 1) {
      alert("Shared seating needs exactly one table.");
      return;
    }
    if (form.kind !== "SHARED" && form.tableIds.length < 2) {
      alert("Family and combined groups need at least two tables.");
      return;
    }
    const body = { name, kind: form.kind, table_ids: form.tableIds };
    if (editing) {
      await apiFetch(`/table-groups/${editing.id}/`, { method: "PATCH", body: JSON.stringify(body) });
    } else {
      await apiFetch("/table-groups/", { method: "POST", body: JSON.stringify(body) });
    }
    setOpen(false);
    await loadGroups();
    onChanged();
  }

  async function removeGroup(group: TableGroup) {
    const busy = group.tables.filter((t) => t.status !== "FREE");
    if (busy.length) {
      alert(`Cannot remove "${group.name}" — ${busy.length} table(s) are in use.`);
      return;
    }
    confirm(
      "Remove group?",
      `Remove group "${group.name}" and unlink its tables?`,
      async () => {
        await apiFetch(`/table-groups/${group.id}/`, { method: "DELETE" });
        await loadGroups();
        onChanged();
      },
      { primaryLabel: "Remove", tone: "danger" },
    );
  }

  function toggleTableId(id: string) {
    setForm((prev) => {
      const has = prev.tableIds.includes(id);
      if (has) return { ...prev, tableIds: prev.tableIds.filter((x) => x !== id) };
      if (prev.kind === "SHARED") return { ...prev, tableIds: [id] };
      return { ...prev, tableIds: [...prev.tableIds, id] };
    });
  }

  const pickableTables = useMemo(() => {
    if (editing) {
      const currentIds = new Set(editing.tables.map((t) => t.id));
      return tables.filter((t) => !t.group_id || currentIds.has(t.id));
    }
    return ungroupedTables.length ? ungroupedTables : tables.filter((t) => !t.group_id);
  }, [tables, ungroupedTables, editing]);

  return (
    <div className="fp-groups-panel panel">
      <div className="fp-groups-head">
        <div>
          <strong className="section-title">Table groups</strong>
          <p className="meta-line">
            Shared seating for one table, or link multiple tables as a family / combined party.
          </p>
        </div>
        <div className="fp-groups-actions">
          <button type="button" className="btn btn-ghost" onClick={() => openCreate("SHARED")}>
            + Shared table
          </button>
          <button type="button" className="btn btn-primary" onClick={() => openCreate("FAMILY")}>
            + Table group
          </button>
        </div>
      </div>

      {groups.length === 0 ? (
        <p className="fp-groups-empty meta-line">
          No groups yet. Mark a communal table as shared, or combine tables for families and large parties.
        </p>
      ) : (
        <div className="fp-groups-list">
          {groups.map((group) => (
            <article key={group.id} className={`fp-group-card fp-group-${group.kind.toLowerCase()}`}>
              <div className="fp-group-card-head">
                <div>
                  <strong>{group.name}</strong>
                  <span className="fp-group-kind">{KIND_LABELS[group.kind]}</span>
                </div>
                <div className="fp-group-card-actions">
                  <button type="button" className="btn btn-ghost btn-sm" onClick={() => openEdit(group)}>
                    Edit
                  </button>
                  <button type="button" className="btn btn-danger btn-sm" onClick={() => removeGroup(group)}>
                    Remove
                  </button>
                </div>
              </div>
              <p className="fp-group-tables">
                {group.tables.map((t) => t.name).join(" · ")}
                <span className="fp-group-meta">
                  {group.tables.length} table{group.tables.length === 1 ? "" : "s"} · {group.total_seats} seats
                </span>
              </p>
            </article>
          ))}
        </div>
      )}

      <Offcanvas
        open={open}
        title={editing ? "Edit table group" : "New table group"}
        onClose={() => setOpen(false)}
        onSubmit={submitGroup}
        submitLabel={editing ? "Save group" : "Create group"}
      >
        <div className="field">
          <label>Group name</label>
          <input
            value={form.name}
            onChange={(e) => setForm({ ...form, name: e.target.value })}
            placeholder="e.g. Smith family, Communal bar"
            required
            autoFocus
          />
        </div>

        <div className="field">
          <label>Type</label>
          <select
            value={form.kind}
            onChange={(e) => {
              const kind = e.target.value as TableGroupKind;
              setForm((prev) => ({
                ...prev,
                kind,
                tableIds: kind === "SHARED" ? prev.tableIds.slice(0, 1) : prev.tableIds,
              }));
            }}
          >
            {(Object.keys(KIND_LABELS) as TableGroupKind[]).map((k) => (
              <option key={k} value={k}>
                {KIND_LABELS[k]}
              </option>
            ))}
          </select>
          <p className="meta-line">{KIND_HINTS[form.kind]}</p>
        </div>

        <div className="field">
          <label>
            {form.kind === "SHARED" ? "Table" : "Tables in this group"}
            {form.kind === "SHARED" ? "" : ` (${form.tableIds.length} selected)`}
          </label>
          {pickableTables.length === 0 ? (
            <p className="meta-line">All tables are already assigned. Free a table or edit an existing group.</p>
          ) : (
            <div className="fp-group-pick-list">
              {pickableTables.map((table) => (
                <label key={table.id} className="fp-group-pick-item">
                  <input
                    type={form.kind === "SHARED" ? "radio" : "checkbox"}
                    name="group-table"
                    checked={form.tableIds.includes(table.id)}
                    onChange={() => toggleTableId(table.id)}
                  />
                  <span>
                    <strong>{table.name}</strong>
                    <span className="meta-line">
                      {table.seats} seats
                      {table.area_name ? ` · ${table.area_name}` : ""}
                    </span>
                  </span>
                </label>
              ))}
            </div>
          )}
        </div>
      </Offcanvas>
      {dialog}
    </div>
  );
}

export function canSelectTableForOrder(table: FloorTable): boolean {
  // Free = new seating; Occupied/Billing = add more items to an open table.
  const open = table.status === "FREE" || table.status === "OCCUPIED" || table.status === "BILLING";
  if (table.is_shareable || table.group_kind === "SHARED") {
    return open;
  }
  if (table.group_kind === "FAMILY" || table.group_kind === "COMBINED") {
    return open;
  }
  return open;
}

export function selectionIdsForTable(table: FloorTable | undefined, tableId: string): string[] {
  if (!table || table.id !== tableId) return tableId ? [tableId] : [];
  if (table.group_kind === "FAMILY" || table.group_kind === "COMBINED") {
    return table.group_table_ids?.length ? table.group_table_ids : [table.id];
  }
  return [table.id];
}

export function orderTableIdForSelection(table: FloorTable | undefined): string {
  if (!table) return "";
  if (table.group_kind === "FAMILY" || table.group_kind === "COMBINED") {
    return table.group_primary_table_id ?? table.group_table_ids?.[0] ?? table.id;
  }
  return table.id;
}

export function selectionLabel(table: FloorTable | undefined): string {
  if (!table) return "";
  if (table.group_kind === "FAMILY" || table.group_kind === "COMBINED") {
    const names = table.group_table_names?.join(" + ") ?? table.name;
    return `${table.group_name ?? "Group"} (${names})`;
  }
  if (table.is_shareable || table.group_kind === "SHARED") {
    return `${table.name} · shared seating`;
  }
  return table.name;
}
