/**
 * Modifiers as they come back on order / invoice / receipt / credit-note / KDS lines
 * (docs/v2/types/modifiers.md). Display-only helpers shared by POS, KDS, bills and receipts.
 *
 * An older API sends no `modifiers` at all, the receipt sends `{ name, price }`, order lines
 * send the full snapshot, and the KDS contract allows bare names — so every reader goes
 * through `lineModifiers()` instead of trusting the shape.
 */

import { moneyUnits } from "./money";

/** Snapshot on an order / invoice line. Only `name` is guaranteed on every surface. */
export type LineModifier = {
  option_id?: string;
  group_id?: string;
  group_name?: string;
  name: string;
  /** Per unit, already inside the line's `unit_price`. "0.00" for a free choice. */
  price?: string;
};

/** What a line's `modifiers` field may hold on any surface (KDS may send plain names). */
export type LineModifiersField = ReadonlyArray<LineModifier | string> | null | undefined;

export type DisplayModifier = { name: string; price: string };

/** Normalise a line's `modifiers` (missing → [], names → `{ name, price: "0.00" }`), in API order. */
export function lineModifiers(raw: LineModifiersField): DisplayModifier[] {
  if (!Array.isArray(raw)) return [];
  const out: DisplayModifier[] = [];
  for (const m of raw as ReadonlyArray<unknown>) {
    if (typeof m === "string") {
      if (m.trim()) out.push({ name: m.trim(), price: "0.00" });
    } else if (m && typeof m === "object" && typeof (m as LineModifier).name === "string") {
      const { name, price } = m as LineModifier;
      if (name.trim()) out.push({ name: name.trim(), price: typeof price === "string" ? price : "0.00" });
    }
  }
  return out;
}

/** Just the names, in snapshot order (KDS, accessible labels). */
export function lineModifierNames(raw: LineModifiersField): string[] {
  return lineModifiers(raw).map((m) => m.name);
}

/** True when a modifier adds money (prices are shown only then). */
export function isPricedModifier(price: string | number | null | undefined): boolean {
  return moneyUnits(price) > 0;
}

/** "Masala Dosa + Extra cheese + Mild spice" — tells identical dishes apart for screen readers. */
export function nameWithModifiers(name: string, raw: LineModifiersField): string {
  const names = lineModifierNames(raw);
  return names.length ? `${name} + ${names.join(" + ")}` : name;
}
