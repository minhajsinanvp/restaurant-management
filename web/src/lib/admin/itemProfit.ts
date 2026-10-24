/** Profit per item report — docs/v2/types/reporting.md § Item profit. */

export type ItemProfitRow = {
  menu_item_id: string;
  variant_id: string | null;
  name: string;
  variant_name: string;
  quantity: string;
  revenue: string;
  unit_cost: string | null;
  cost: string | null;
  profit: string | null;
  margin_pct: string | null;
  cost_status: "ok" | "no_recipe" | "missing_cost";
  missing_costs: string[];
};

export type ItemProfitReport = {
  date_from: string;
  date_to: string;
  timezone: string;
  currency_code: string;
  branch_scope: "all" | "branch";
  items: ItemProfitRow[];
  totals: {
    revenue: string;
    costed_revenue: string;
    cost: string;
    profit: string;
    margin_pct: string | null;
  };
};

export type ProfitSort = "profit" | "margin" | "quantity" | "revenue";

/** Rows that can't be costed always go last, by revenue; the rest by the chosen column. */
export function sortProfitRows(rows: readonly ItemProfitRow[], by: ProfitSort): ItemProfitRow[] {
  const key = (r: ItemProfitRow): number => {
    if (by === "quantity") return Number(r.quantity);
    if (by === "revenue") return Number(r.revenue);
    if (by === "margin") return Number(r.margin_pct ?? Number.NEGATIVE_INFINITY);
    return Number(r.profit ?? Number.NEGATIVE_INFINITY);
  };
  return [...rows].sort((a, b) => {
    const aOk = a.cost_status === "ok";
    const bOk = b.cost_status === "ok";
    if (aOk !== bOk && (by === "profit" || by === "margin")) return aOk ? -1 : 1;
    return key(b) - key(a) || Number(b.revenue) - Number(a.revenue);
  });
}

/** "Alfaham · Quarter" or "Alfaham". */
export function profitRowName(r: Pick<ItemProfitRow, "name" | "variant_name">): string {
  return r.variant_name ? `${r.name} · ${r.variant_name}` : r.name;
}
