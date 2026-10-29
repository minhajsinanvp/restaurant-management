/**
 * Admin → Menu → Variants: the body of `POST /catalog/items/<id>/variants/` and
 * `PATCH /catalog/variants/<id>/`.
 *
 * `short_name` (2026-10-30, catalog.md § MenuItemVariant) is what the bill prints after the item,
 * e.g. "CHICKEN BIRIYANI (Q)": up to 6 characters, case kept as typed, "" = not set (the server
 * then uses the first letter of the variant name).
 */

/** Longest short name the shop can type. */
export const VARIANT_SHORT_NAME_MAX = 6;

export type VariantDraft = {
  name: string;
  price: string;
  /** Recipe share as typed ("" or not a positive number = the whole recipe). */
  share: string;
  /** Short name as typed ("" = not set). */
  shortName: string;
};

export type VariantSaveBody = {
  name: string;
  price: string;
  recipe_share: string;
  short_name: string;
  sort_order?: number;
};

/** "0.25" from the field; blank or not a positive number → "1" (the whole recipe). */
export function recipeShareValue(input: string): string {
  const n = Number(input);
  return Number.isFinite(n) && n > 0 ? String(n) : "1";
}

/** The short name to send: trimmed, at most {@link VARIANT_SHORT_NAME_MAX} characters, "" = not set. */
export function variantShortNameValue(input: string): string {
  return Array.from(input.trim()).slice(0, VARIANT_SHORT_NAME_MAX).join("").trim();
}

/**
 * What prints when the short name is empty: the variant's first letter in capitals ("Half" → "H").
 * A name that doesn't start with a letter ("250ml") prints whole, so there is no letter to show: "".
 */
export function variantShortNameFallback(name: string): string {
  const first = Array.from(name.trim())[0] ?? "";
  return /^\p{L}$/u.test(first) ? first.toUpperCase() : "";
}

/** Body for a new variant (`sortOrder` = its place in the list) or, without it, for an edit. */
export function variantSaveBody(d: VariantDraft, sortOrder?: number): VariantSaveBody {
  return {
    name: d.name.trim(),
    price: d.price,
    recipe_share: recipeShareValue(d.share),
    short_name: variantShortNameValue(d.shortName),
    ...(sortOrder === undefined ? {} : { sort_order: sortOrder }),
  };
}
