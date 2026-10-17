/**
 * Admin → Menu → Modifiers: API calls, a small loader hook and pure form rules.
 * Contract: docs/v2/types/modifiers.md § Catalog API. Writes are owner/manager only.
 */

import { useCallback, useEffect, useState } from "react";

import { moneyUnits } from "../money";
import { api, ApiError } from "./api";
import type { ModifierGroup, ModifierOption } from "./types";

/** Contract limits (modifiers.md § Model). */
export const MODIFIER_LIMITS = {
  nameMax: 64,
  selectMax: 20,
  optionsPerGroup: 30,
  groupsPerItem: 10,
} as const;

export type NewOptionDraft = { name: string; price: string };

export type GroupDraft = {
  name: string;
  required: boolean;
  /** "Pick up to N" as typed. */
  maxSelect: string;
};

// ---------------------------------------------------------------------------- pure rules

/** A price the API accepts: ≥ 0, at most 2 decimals ("20", "20.5", "0.00"). */
export function isValidModifierPrice(price: string): boolean {
  return /^\d{1,10}(\.\d{1,2})?$/.test(price.trim());
}

/** Normalised price for the API ("" → "0.00"). */
export function normaliseModifierPrice(price: string): string {
  const p = price.trim();
  return p === "" ? "0.00" : p;
}

/**
 * Required/optional + "pick up to N" → `min_select` / `max_select`. Required means at least
 * one; a stricter minimum set through the API (e.g. "pick exactly 2") is kept when it still
 * fits under the new maximum.
 */
export function selectRule(draft: GroupDraft, previousMin = 0): { min_select: number; max_select: number } {
  const max = Math.max(1, Math.min(MODIFIER_LIMITS.selectMax, Math.floor(Number(draft.maxSelect)) || 1));
  if (!draft.required) return { min_select: 0, max_select: max };
  return { min_select: Math.max(1, Math.min(previousMin, max)), max_select: max };
}

export function draftFromGroup(group: ModifierGroup | null): GroupDraft {
  if (!group) return { name: "", required: false, maxSelect: "1" };
  return { name: group.name, required: group.min_select > 0, maxSelect: String(group.max_select) };
}

function nameProblem(name: string, what: string): string | null {
  const n = name.trim();
  if (!n) return `Enter ${/^[aeiou]/.test(what) ? "an" : "a"} ${what} name`;
  if (n.length > MODIFIER_LIMITS.nameMax) return `${what[0].toUpperCase()}${what.slice(1)} name is too long (max ${MODIFIER_LIMITS.nameMax})`;
  return null;
}

/** Problem with an option row, or null. `taken` = other option names in the group. */
export function optionProblem(option: NewOptionDraft, taken: readonly string[] = []): string | null {
  const nameErr = nameProblem(option.name, "option");
  if (nameErr) return nameErr;
  if (!isValidModifierPrice(normaliseModifierPrice(option.price))) {
    return `Price for ${option.name.trim()} must be 0 or more, with at most 2 decimals`;
  }
  const key = option.name.trim().toLowerCase();
  if (taken.some((t) => t.trim().toLowerCase() === key)) return `${option.name.trim()} is already in this group`;
  return null;
}

/**
 * First problem with the group form, or null. `activeOptions` = how many options the group
 * will have (a required group needs at least `min_select` of them).
 */
export function groupDraftProblem(draft: GroupDraft, activeOptions: number, previousMin = 0): string | null {
  const nameErr = nameProblem(draft.name, "group");
  if (nameErr) return nameErr;
  const n = Number(draft.maxSelect);
  if (!Number.isInteger(n) || n < 1 || n > MODIFIER_LIMITS.selectMax) {
    return `"Pick up to" must be a whole number from 1 to ${MODIFIER_LIMITS.selectMax}`;
  }
  const { min_select } = selectRule(draft, previousMin);
  if (min_select > activeOptions) {
    return min_select === 1
      ? "A required group needs at least one option"
      : `A group that needs ${min_select} picks needs at least ${min_select} options`;
  }
  return null;
}

/** Problems with the option rows of a new group (empty rows are skipped), or null. */
export function newOptionsProblem(rows: readonly NewOptionDraft[]): string | null {
  const filled = rows.filter((r) => r.name.trim() || r.price.trim());
  if (filled.length > MODIFIER_LIMITS.optionsPerGroup) {
    return `At most ${MODIFIER_LIMITS.optionsPerGroup} options per group`;
  }
  for (let i = 0; i < filled.length; i += 1) {
    const err = optionProblem(filled[i], filled.slice(0, i).map((r) => r.name));
    if (err) return err;
  }
  return null;
}

/** Item edit: tick appends (pick order = POS order), untick removes. Capped at 10 groups. */
export function toggleGroupId(ids: readonly string[], id: string): string[] {
  if (ids.includes(id)) return ids.filter((x) => x !== id);
  if (ids.length >= MODIFIER_LIMITS.groupsPerItem) return [...ids];
  return [...ids, id];
}

export function sameIds(a: readonly string[], b: readonly string[]): boolean {
  return a.length === b.length && a.every((id, i) => id === b[i]);
}

export function activeOptions(group: Pick<ModifierGroup, "options">): ModifierOption[] {
  return group.options.filter((o) => o.is_active);
}

/** Groups the POS can show: active with ≥1 active option (what the printer warning counts). */
export function liveModifierGroups(groups: readonly ModifierGroup[]): ModifierGroup[] {
  return groups.filter((g) => g.is_active && activeOptions(g).length > 0);
}

/** "Extra cheese +₹20.00", "Mild spice (free)". */
export function optionLabel(option: Pick<ModifierOption, "name" | "price">, money: (v: string) => string): string {
  return moneyUnits(option.price) > 0 ? `${option.name} +${money(option.price)}` : `${option.name} (free)`;
}

// ---------------------------------------------------------------------------- API

export function listModifierGroups(): Promise<ModifierGroup[]> {
  return api<ModifierGroup[]>("/catalog/modifier-groups/?include_inactive=1");
}

export function createModifierGroup(body: {
  name: string;
  min_select: number;
  max_select: number;
  sort_order?: number;
  options?: { name: string; price: string; sort_order?: number }[];
}): Promise<ModifierGroup> {
  return api<ModifierGroup>("/catalog/modifier-groups/", { method: "POST", body });
}

export function updateModifierGroup(
  id: string,
  patch: Partial<Pick<ModifierGroup, "name" | "min_select" | "max_select" | "sort_order" | "is_active">>,
): Promise<ModifierGroup> {
  return api<ModifierGroup>(`/catalog/modifier-groups/${id}/`, { method: "PATCH", body: patch });
}

/** Soft delete: items keep the link, the POS stops showing the group. */
export function deactivateModifierGroup(id: string): Promise<unknown> {
  return api(`/catalog/modifier-groups/${id}/`, { method: "DELETE" });
}

export function createModifierOption(
  groupId: string,
  body: { name: string; price: string; sort_order?: number },
): Promise<ModifierOption> {
  return api<ModifierOption>(`/catalog/modifier-groups/${groupId}/options/`, { method: "POST", body });
}

export function updateModifierOption(
  id: string,
  patch: Partial<Pick<ModifierOption, "name" | "price" | "sort_order" | "is_active">>,
): Promise<ModifierOption> {
  return api<ModifierOption>(`/catalog/modifier-options/${id}/`, { method: "PATCH", body: patch });
}

export function deactivateModifierOption(id: string): Promise<unknown> {
  return api(`/catalog/modifier-options/${id}/`, { method: "DELETE" });
}

/** Replace an item's groups; array order = order the POS asks. */
export function setItemModifierGroups(itemId: string, groupIds: string[]): Promise<unknown> {
  return api(`/catalog/items/${itemId}/modifier-groups/`, { method: "PUT", body: { group_ids: groupIds } });
}

/** All groups incl. inactive (admin). `groups` is null until the first load finishes. */
export function useModifierGroups(enabled: boolean): {
  groups: ModifierGroup[] | null;
  error: string | null;
  reload: () => Promise<void>;
} {
  const [groups, setGroups] = useState<ModifierGroup[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const reload = useCallback(async () => {
    try {
      const rows = await listModifierGroups();
      setGroups(
        [...rows].sort((a, b) => a.sort_order - b.sort_order || a.name.localeCompare(b.name)),
      );
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load modifier groups");
    }
  }, []);

  useEffect(() => {
    if (enabled) void reload();
  }, [enabled, reload]);

  return { groups, error, reload };
}
