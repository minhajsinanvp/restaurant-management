/**
 * Admin → Menu → Kitchen notes: API calls, a small loader hook and pure form rules.
 * Contract: docs/v2/types/kitchen-notes.md § Preset model / API. Writes are owner/manager only.
 */

import { useCallback, useEffect, useState } from "react";

import { KITCHEN_NOTE_PRESET_MAX, normaliseKitchenNote } from "../pos/kitchenNotes";
import { api, ApiError } from "./api";
import type { Category, KitchenNote } from "./types";

/** Contract limits (kitchen-notes.md § Preset model). */
export const KITCHEN_NOTE_LIMITS = {
  textMax: KITCHEN_NOTE_PRESET_MAX,
  activePerShop: 40,
  sortOrderMax: 1_000_000,
} as const;

export type KitchenNoteForm = {
  text: string;
  /** [] = every item. */
  categoryIds: string[];
  /** As typed. */
  sortOrder: string;
};

// ---------------------------------------------------------------------------- pure rules

/** Active first, then removed; each by sort_order, then text. */
export function orderKitchenNotes(notes: readonly KitchenNote[]): KitchenNote[] {
  const by = (a: KitchenNote, b: KitchenNote) => a.sort_order - b.sort_order || a.text.localeCompare(b.text);
  return [...notes.filter((n) => n.is_active).sort(by), ...notes.filter((n) => !n.is_active).sort(by)];
}

export function activeKitchenNoteCount(notes: readonly KitchenNote[] | null): number {
  return (notes ?? []).filter((n) => n.is_active).length;
}

/** Sort order for a new preset: after the last active one (the server's default too). */
export function nextKitchenNoteSortOrder(notes: readonly KitchenNote[] | null): number {
  const active = (notes ?? []).filter((n) => n.is_active);
  const next = active.length ? Math.max(...active.map((n) => n.sort_order)) + 1 : 0;
  return Math.min(next, KITCHEN_NOTE_LIMITS.sortOrderMax);
}

export function formFromKitchenNote(note: KitchenNote | null, nextSortOrder: number): KitchenNoteForm {
  if (!note) return { text: "", categoryIds: [], sortOrder: String(nextSortOrder) };
  return { text: note.text, categoryIds: [...note.category_ids], sortOrder: String(note.sort_order) };
}

/** Tick / untick a category (order doesn't matter; kept in tick order). */
export function toggleCategoryId(ids: readonly string[], id: string): string[] {
  return ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id];
}

function sameIdSet(a: readonly string[], b: readonly string[]): boolean {
  return a.length === b.length && a.every((id) => b.includes(id));
}

/**
 * First problem with the form, or null. `others` = every other preset (active and removed)
 * for the duplicate check; `activeCount` = active presets now; `editing` = the preset being
 * edited (null = new).
 */
export function kitchenNoteFormProblem(
  form: KitchenNoteForm,
  { others, activeCount, editing }: { others: readonly KitchenNote[]; activeCount: number; editing: KitchenNote | null },
): string | null {
  const text = normaliseKitchenNote(form.text);
  if (!text) return "Enter the note text";
  if (Array.from(text).length > KITCHEN_NOTE_LIMITS.textMax) {
    return `Note text is too long (max ${KITCHEN_NOTE_LIMITS.textMax})`;
  }
  const clash = others.find((n) => normaliseKitchenNote(n.text).toLowerCase() === text.toLowerCase());
  if (clash?.is_active) return `“${clash.text}” already exists`;
  if (clash && editing) return `“${clash.text}” is a removed note — restore it instead`;
  const order = form.sortOrder.trim();
  if (!/^\d{1,7}$/.test(order) || Number(order) > KITCHEN_NOTE_LIMITS.sortOrderMax) {
    return `Sort order must be a whole number from 0 to ${KITCHEN_NOTE_LIMITS.sortOrderMax}`;
  }
  // Re-adding a removed text reactivates it on the server, so it counts as a new active one.
  if (!editing && activeCount >= KITCHEN_NOTE_LIMITS.activePerShop) {
    return `At most ${KITCHEN_NOTE_LIMITS.activePerShop} active notes per shop — remove one first`;
  }
  return null;
}

/** `POST` body for a new preset. */
export function kitchenNoteCreateBody(form: KitchenNoteForm): {
  text: string;
  category_ids: string[];
  sort_order: number;
} {
  return {
    text: normaliseKitchenNote(form.text),
    category_ids: [...form.categoryIds],
    sort_order: Number(form.sortOrder.trim()),
  };
}

/** `PATCH` body with only what changed ({} = nothing to save). */
export function kitchenNotePatch(
  note: KitchenNote,
  form: KitchenNoteForm,
): Partial<Pick<KitchenNote, "text" | "category_ids" | "sort_order">> {
  const body = kitchenNoteCreateBody(form);
  const patch: Partial<Pick<KitchenNote, "text" | "category_ids" | "sort_order">> = {};
  if (body.text !== note.text) patch.text = body.text;
  if (!sameIdSet(body.category_ids, note.category_ids)) patch.category_ids = body.category_ids;
  if (body.sort_order !== note.sort_order) patch.sort_order = body.sort_order;
  return patch;
}

/**
 * "All items", or the category names in menu order ("Beverages, Desserts"). Ids the shop no
 * longer has show as "removed category".
 */
export function kitchenNoteScopeLabel(
  note: Pick<KitchenNote, "category_ids">,
  categories: readonly Pick<Category, "id" | "name" | "sort_order">[],
): string {
  const ids = note.category_ids ?? [];
  if (ids.length === 0) return "All items";
  const known = [...categories]
    .filter((c) => ids.includes(c.id))
    .sort((a, b) => a.sort_order - b.sort_order || a.name.localeCompare(b.name))
    .map((c) => c.name);
  const missing = ids.length - known.length;
  if (missing > 0) known.push(missing === 1 ? "1 removed category" : `${missing} removed categories`);
  return known.join(", ");
}

// ---------------------------------------------------------------------------- API

export function listKitchenNotes(): Promise<KitchenNote[]> {
  return api<KitchenNote[]>("/catalog/kitchen-notes/?include_inactive=1");
}

/** Re-adding a removed text reactivates it (server side). */
export function createKitchenNote(body: {
  text: string;
  category_ids?: string[];
  sort_order?: number;
}): Promise<KitchenNote> {
  return api<KitchenNote>("/catalog/kitchen-notes/", { method: "POST", body });
}

export function updateKitchenNote(
  id: string,
  patch: Partial<Pick<KitchenNote, "text" | "category_ids" | "sort_order" | "is_active">>,
): Promise<KitchenNote> {
  return api<KitchenNote>(`/catalog/kitchen-notes/${id}/`, { method: "PATCH", body: patch });
}

/** Soft delete: the POS stops offering it; notes already on lines stay. */
export function deactivateKitchenNote(id: string): Promise<unknown> {
  return api(`/catalog/kitchen-notes/${id}/`, { method: "DELETE" });
}

/** All presets incl. removed (admin). `notes` is null until the first load finishes. */
export function useKitchenNotes(enabled: boolean): {
  notes: KitchenNote[] | null;
  error: string | null;
  reload: () => Promise<void>;
} {
  const [notes, setNotes] = useState<KitchenNote[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const reload = useCallback(async () => {
    try {
      const rows = await listKitchenNotes();
      setNotes(orderKitchenNotes(rows));
      setError(null);
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.status === 404
            ? `Kitchen notes need a newer MeelMate server. ${err.message}`
            : err.message
          : "Could not load kitchen notes",
      );
    }
  }, []);

  useEffect(() => {
    if (enabled) void reload();
  }, [enabled, reload]);

  return { notes, error, reload };
}
