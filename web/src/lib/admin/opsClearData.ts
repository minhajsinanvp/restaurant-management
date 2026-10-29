/** Superadmin → shop → Clear data (docs/v2/types/ops-admin.md § Clear shop data). */

export type OpsClearModule = {
  key: string;
  label: string;
  hint: string;
  /** Active rows a clear would hide now. */
  count: number;
  /** e.g. "6 categories · 42 menu items" */
  summary: string;
};

export type OpsShopDataClear = {
  id: string;
  modules: string[];
  counts: Record<string, number>;
  created_at: string;
  cleared_by: string | null;
  restored_at: string | null;
  restored_by: string | null;
  restore_counts: Record<string, number>;
  restore_notes: string[];
};

export type OpsClearOverview = {
  modules: OpsClearModule[];
  open_table_tickets: number;
  history: OpsShopDataClear[];
};

/** "Menu 48 · Tables 8": counts in module order, labelled from the overview. */
export function clearCountsText(
  counts: Record<string, number>,
  modules: readonly Pick<OpsClearModule, "key" | "label">[],
): string {
  const labels = new Map(modules.map((m) => [m.key, m.label]));
  const order = [...modules.map((m) => m.key), ...Object.keys(counts).filter((k) => !labels.has(k))];
  return order
    .filter((key) => key in counts)
    .map((key) => `${labels.get(key) ?? key} ${counts[key]}`)
    .join(" · ");
}

function ticketsText(n: number): string {
  return n === 1 ? "1 table ticket is still open" : `${n} table tickets are still open`;
}

/** Why Clear can't run with these ticks, or null (the server checks the same rules). */
export function clearBlockedReason(
  selected: ReadonlySet<string>,
  overview: Pick<OpsClearOverview, "modules" | "open_table_tickets"> | null,
): string | null {
  if (!overview) return "Loading…";
  if (selected.size === 0) return "Tick at least one module.";
  if (selected.has("tables") && overview.open_table_tickets > 0) {
    return `${ticketsText(overview.open_table_tickets)}. Bill or cancel them first, or untick Tables.`;
  }
  const total = overview.modules
    .filter((m) => selected.has(m.key))
    .reduce((sum, m) => sum + m.count, 0);
  if (total === 0) return "Nothing to hide in the ticked modules.";
  return null;
}

/** Ticked modules that have something to hide, in module order, as "Menu (6 categories · …)". */
export function clearPlanLines(
  selected: ReadonlySet<string>,
  modules: readonly OpsClearModule[],
): string[] {
  return modules
    .filter((m) => selected.has(m.key))
    .map((m) => `${m.label} (${m.summary})`);
}
