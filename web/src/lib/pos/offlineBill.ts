/**
 * Offline table bill (docs/v2/types/offline.md § Offline bill estimate): what the ticket shows
 * until the queued `order.bill` syncs. Same maths as the server and as Quick bill
 * (`estimateQuickTotal`): the shop's own tax settings and each dish's own GST rate from the
 * cached menu, never a flat percent. A shop whose prices include GST, or that has tax off,
 * shows exactly the menu total.
 */
import { lineDiscountOf, lineGross, previewLineDiscount } from "./lineDiscounts";
import { lineCarriesPacking } from "./packing";
import { estimateQuickTotal, type QuickCartLine, type QuickTaxContext } from "./quickBill";
import type { MenuItem, OrderLine } from "./types";

export type OfflineBillTotals = {
  subtotal: string;
  taxable_value: string;
  packing_charge_amount: string;
  tax_amount: string;
  total: string;
  round_off: string;
};

type Item = Pick<MenuItem, "id" | "tax_rate" | "packing_charge">;

/** A dish switched off since it was ordered is not in the menu: the menu's most common rate. */
function commonRate(menu: readonly Item[]): string {
  const counts = new Map<string, number>();
  for (const m of menu) if (m.tax_rate != null) counts.set(String(m.tax_rate), (counts.get(String(m.tax_rate)) ?? 0) + 1);
  return [...counts].sort((a, b) => b[1] - a[1])[0]?.[0] ?? "0";
}

/** Line value after its discount, worked out again: an offline qty change leaves the old amount. */
function netNow(line: OrderLine): string {
  const gross = lineGross(line);
  const d = lineDiscountOf(line);
  if (d.type === "none") return gross;
  return previewLineDiscount(gross, d.type, d.value).net;
}

export function offlineBillTotals(
  lines: readonly OrderLine[],
  menu: readonly Item[],
  ctx: QuickTaxContext,
  opts: { parcel: boolean },
): OfflineBillTotals {
  const fallbackRate = commonRate(menu);
  const byId = new Map(menu.map((m) => [m.id, m]));
  const cart = lines.map((line): QuickCartLine => {
    const item = line.menu_item ? byId.get(line.menu_item) : undefined;
    const qty = Number(line.quantity) || 0;
    return {
      key: line.id,
      menu_item_id: line.menu_item ?? "",
      variant_id: null,
      name: line.name_snapshot,
      modifier_names: [],
      modifier_option_ids: [],
      kitchen_note: "",
      // One "unit" = the whole line after its item discount / complimentary.
      unit_price: netNow(line),
      qty: 1,
      tax_rate: String(item?.tax_rate ?? fallbackRate),
      packing_unit: lineCarriesPacking(line) ? String(Number(item?.packing_charge ?? 0) * qty) : "0",
    };
  });
  const t = estimateQuickTotal(cart, ctx, { parcel: opts.parcel });
  const taxable = Number(t.total) - Number(t.round_off) - Number(t.tax);
  return {
    subtotal: t.subtotal,
    taxable_value: taxable.toFixed(2),
    packing_charge_amount: t.packing,
    tax_amount: t.tax,
    total: t.total,
    round_off: t.round_off,
  };
}
