/** Plate portion sizes with optional per-size menu prices. */

export type Portion = "FULL" | "HALF" | "THREE_QUARTER" | "QUARTER";

export type PortionPricedItem = {
  name: string;
  price: number;
  price_half?: number | null;
  price_three_quarter?: number | null;
  price_quarter?: number | null;
};

export type PortionOption = {
  portion: Portion;
  label: string;
  short: string;
  price: number;
};

const ORDER: Portion[] = ["FULL", "THREE_QUARTER", "HALF", "QUARTER"];

const META: Record<Portion, { label: string; short: string }> = {
  FULL: { label: "Full", short: "Full" },
  THREE_QUARTER: { label: "Three-quarter", short: "¾" },
  HALF: { label: "Half", short: "Half" },
  QUARTER: { label: "Quarter", short: "¼" },
};

function priceFor(item: PortionPricedItem, portion: Portion): number | null {
  if (portion === "FULL") return item.price;
  if (portion === "HALF") {
    return item.price_half != null && item.price_half >= 0 ? item.price_half : null;
  }
  if (portion === "THREE_QUARTER") {
    return item.price_three_quarter != null && item.price_three_quarter >= 0
      ? item.price_three_quarter
      : null;
  }
  return item.price_quarter != null && item.price_quarter >= 0 ? item.price_quarter : null;
}

/** Offered portions for this menu item (Full always; others only if price set). */
export function portionOptions(item: PortionPricedItem): PortionOption[] {
  const out: PortionOption[] = [];
  for (const portion of ORDER) {
    const price = priceFor(item, portion);
    if (price == null) continue;
    const meta = META[portion];
    out.push({ portion, label: meta.label, short: meta.short, price });
  }
  return out;
}

export function hasVariablePortions(item: PortionPricedItem): boolean {
  return portionOptions(item).length > 1;
}

export function portionLabel(portion: Portion): string {
  return META[portion]?.label ?? "Full";
}

export function lineDisplayName(baseName: string, portion: Portion): string {
  if (portion === "FULL") return baseName;
  return `${baseName} (${portionLabel(portion)})`;
}

export function cartLineKey(menuItemId: string, portion: Portion): string {
  return `${menuItemId}:${portion}`;
}
