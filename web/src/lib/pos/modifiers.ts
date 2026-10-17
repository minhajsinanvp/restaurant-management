/**
 * POS modifier picking — pure rules for the add-item sheet (docs/v2/types/modifiers.md).
 *
 * Selection is `{ [groupId]: optionId[] }`. Validation mirrors the server's messages
 * ("Choose Spice level", "Pick at most 2 from Add-ons") so the cashier sees the same reason
 * whether the sheet blocks the tap or the API rejects a stale menu. Money is decimal-safe.
 */

import { addMoney, moneyUnits } from "@/lib/money";

import type { MenuItem, MenuModifierGroup, MenuModifierOption } from "./types";

export type ModifierSelection = Readonly<Record<string, readonly string[]>>;

export type ModifierValidation = {
  valid: boolean;
  /** First problem in link order — shown next to the disabled Add button. */
  message: string | null;
  /** Problem per group id (for marking the group). */
  errors: Readonly<Record<string, string>>;
};

/** The item's groups, tolerant of an older API / cached menu (no field) and empty groups. */
export function itemModifierGroups(item: Pick<MenuItem, "modifier_groups">): MenuModifierGroup[] {
  const groups = Array.isArray(item.modifier_groups) ? item.modifier_groups : [];
  return groups.filter((g) => g && Array.isArray(g.options) && g.options.length > 0);
}

/** Single choice → radio chips. */
export function isSingleChoice(group: Pick<MenuModifierGroup, "max_select">): boolean {
  return group.max_select <= 1;
}

export function isRequiredGroup(group: Pick<MenuModifierGroup, "min_select">): boolean {
  return group.min_select > 0;
}

/** "Required · pick 1", "Optional · up to 3", "Required · pick 2", "Required · pick 1–3". */
export function groupRuleLabel(group: Pick<MenuModifierGroup, "min_select" | "max_select">): string {
  const { min_select: min, max_select: max } = group;
  if (min <= 0) return max <= 1 ? "Optional · pick 1" : `Optional · up to ${max}`;
  if (min >= max) return `Required · pick ${max}`;
  return `Required · pick ${min}–${max}`;
}

/** Option ids picked in a group, keeping only ids the group still offers. */
export function pickedIn(selection: ModifierSelection, group: MenuModifierGroup): string[] {
  const picked = selection[group.id] ?? [];
  return picked.filter((id) => group.options.some((o) => o.id === id));
}

/**
 * Tap on an option. Single choice: that option becomes the pick. Multi: toggles it, but a tap
 * that would go past `max_select` is ignored (the chip is disabled in the UI anyway).
 */
export function toggleOption(
  selection: ModifierSelection,
  group: MenuModifierGroup,
  optionId: string,
): ModifierSelection {
  if (!group.options.some((o) => o.id === optionId)) return selection;
  const picked = pickedIn(selection, group);
  if (isSingleChoice(group)) {
    if (picked.length === 1 && picked[0] === optionId) return selection;
    return { ...selection, [group.id]: [optionId] };
  }
  if (picked.includes(optionId)) {
    return { ...selection, [group.id]: picked.filter((id) => id !== optionId) };
  }
  if (picked.length >= group.max_select) return selection;
  return { ...selection, [group.id]: [...picked, optionId] };
}

/** "None" on an optional single-choice group. */
export function clearGroup(selection: ModifierSelection, groupId: string): ModifierSelection {
  if (!(selection[groupId]?.length)) return selection;
  return { ...selection, [groupId]: [] };
}

/** Same wording as the API (modifiers.md § Ordering). */
export function groupError(group: MenuModifierGroup, pickedCount: number): string | null {
  if (pickedCount < group.min_select) {
    return pickedCount === 0 ? `Choose ${group.name}` : `Pick at least ${group.min_select} from ${group.name}`;
  }
  if (pickedCount > group.max_select) return `Pick at most ${group.max_select} from ${group.name}`;
  return null;
}

export function validateSelection(
  groups: readonly MenuModifierGroup[],
  selection: ModifierSelection,
): ModifierValidation {
  const errors: Record<string, string> = {};
  let message: string | null = null;
  for (const g of groups) {
    const err = groupError(g, pickedIn(selection, g).length);
    if (err) {
      errors[g.id] = err;
      message ??= err;
    }
  }
  return { valid: message === null, message, errors };
}

/** Picked options in the order the server snapshots them: group link order, then option order. */
export function selectedOptions(
  groups: readonly MenuModifierGroup[],
  selection: ModifierSelection,
): MenuModifierOption[] {
  const out: MenuModifierOption[] = [];
  for (const g of groups) {
    const picked = new Set(pickedIn(selection, g));
    for (const o of g.options) if (picked.has(o.id)) out.push(o);
  }
  return out;
}

/** `modifier_option_ids` for `POST /orders/<id>/lines/` — ordered, no duplicates. */
export function orderedOptionIds(
  groups: readonly MenuModifierGroup[],
  selection: ModifierSelection,
): string[] {
  return selectedOptions(groups, selection).map((o) => o.id);
}

/** Σ picked option prices, per unit ("35.00"). */
export function modifiersTotal(groups: readonly MenuModifierGroup[], selection: ModifierSelection): string {
  return addMoney(...selectedOptions(groups, selection).map((o) => o.price));
}

/** Base / size price + picked options, per unit — what the line's `unit_price` will be. */
export function unitPriceWithModifiers(
  basePrice: string,
  groups: readonly MenuModifierGroup[],
  selection: ModifierSelection,
): string {
  return addMoney(basePrice, modifiersTotal(groups, selection));
}

/** True when the picked options add money (for "+ ₹35.00 options" hints). */
export function hasModifierCost(groups: readonly MenuModifierGroup[], selection: ModifierSelection): boolean {
  return moneyUnits(modifiersTotal(groups, selection)) > 0;
}
