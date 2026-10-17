/**
 * Kitchen notes — pure rules for the POS (docs/v2/types/kitchen-notes.md).
 *
 * A line note is built as `preset1, preset2 · free text` (presets in tap order, then the
 * free text), e.g. `Less spicy, No onion · for kid`. The server trims, collapses runs of
 * spaces and cuts at 80; the POS normalises the same way up front and refuses to send more
 * than 80 characters, so nothing the cashier typed is silently cut off.
 */

import type { KitchenNote, MenuItem, Order } from "./types";

/** Max characters of a line note (contract § Line note). */
export const KITCHEN_NOTE_MAX = 80;
/** Max characters of one preset's text (contract § Preset model). */
export const KITCHEN_NOTE_PRESET_MAX = 30;
/** Between presets. */
export const PRESET_SEPARATOR = ", ";
/** Between the presets and the free text. */
export const FREE_TEXT_SEPARATOR = " · ";

/** What the picker edits: preset texts in tap order + the free text as typed. */
export type KitchenNoteDraft = { picked: readonly string[]; text: string };

export const EMPTY_KITCHEN_NOTE_DRAFT: KitchenNoteDraft = { picked: [], text: "" };

/** Trim and collapse whitespace runs to one space (same as the server). */
export function normaliseKitchenNote(raw: string | null | undefined): string {
  return (raw ?? "").replace(/\s+/g, " ").trim();
}

/** Characters as the server counts them (code points, so an emoji is 1, not 2). */
export function kitchenNoteLength(note: string): number {
  return Array.from(note).length;
}

function byPresetOrder(a: KitchenNote, b: KitchenNote): number {
  return (a.sort_order ?? 0) - (b.sort_order ?? 0) || a.text.localeCompare(b.text);
}

/**
 * Presets offered for an item: active ones whose category scope is empty (every item) or
 * lists the item's category. An item without category info (old cached menu) only gets the
 * every-item presets, so "No ice" never lands on a dosa. Sorted sort_order, then text.
 */
export function presetsForItem(
  notes: readonly KitchenNote[] | null | undefined,
  item: Pick<MenuItem, "category"> | null | undefined,
): KitchenNote[] {
  if (!Array.isArray(notes)) return [];
  const category = item?.category || null;
  const seen = new Set<string>();
  const out: KitchenNote[] = [];
  for (const n of notes) {
    if (!n || n.is_active === false || typeof n.text !== "string") continue;
    const text = normaliseKitchenNote(n.text);
    const key = text.toLowerCase();
    if (!text || seen.has(key)) continue;
    const ids = Array.isArray(n.category_ids) ? n.category_ids : [];
    if (ids.length > 0 && !(category && ids.includes(category))) continue;
    seen.add(key);
    out.push(text === n.text ? n : { ...n, text });
  }
  return out.sort(byPresetOrder);
}

/** Tap on a preset chip: on → appended (tap order kept), off → removed. */
export function togglePreset(picked: readonly string[], text: string): string[] {
  return picked.includes(text) ? picked.filter((p) => p !== text) : [...picked, text];
}

/** `preset1, preset2 · free text`, normalised; "" when nothing is picked or typed. */
export function buildKitchenNote(picked: readonly string[], text: string): string {
  const presets = picked.map(normaliseKitchenNote).filter(Boolean).join(PRESET_SEPARATOR);
  const free = normaliseKitchenNote(text);
  if (presets && free) return `${presets}${FREE_TEXT_SEPARATOR}${free}`;
  return presets || free;
}

/** "12/80". */
export function kitchenNoteCounter(note: string): string {
  return `${kitchenNoteLength(note)}/${KITCHEN_NOTE_MAX}`;
}

/** Why the note can't be sent (too long), or null. */
export function kitchenNoteProblem(note: string): string | null {
  const len = kitchenNoteLength(note);
  return len > KITCHEN_NOTE_MAX ? `Kitchen note is too long (${len}/${KITCHEN_NOTE_MAX})` : null;
}

/**
 * Existing note → chips + free text for editing (best effort). Leading parts that exactly
 * match an offered preset become chips; the rest is free text. Presets are matched longest
 * first and must end at `, `, ` · ` or the end of the note, so a preset that contains a comma
 * ("No onion, no garlic") still parses, and "No onion" never eats half of it.
 */
export function parseKitchenNote(note: string | null | undefined, presets: readonly string[]): {
  picked: string[];
  text: string;
} {
  const full = normaliseKitchenNote(note);
  const texts = [...new Set(presets.map(normaliseKitchenNote).filter(Boolean))].sort(
    (a, b) => b.length - a.length,
  );
  const picked: string[] = [];
  let rest = full;
  while (rest) {
    let next: string | null = null;
    for (const p of texts) {
      if (picked.includes(p) || !rest.startsWith(p)) continue;
      const after = rest.slice(p.length);
      if (after === "") {
        picked.push(p);
        next = "";
        break;
      }
      if (after.startsWith(PRESET_SEPARATOR)) {
        picked.push(p);
        next = after.slice(PRESET_SEPARATOR.length);
        break;
      }
      if (after.startsWith(FREE_TEXT_SEPARATOR)) {
        picked.push(p);
        return { picked, text: after.slice(FREE_TEXT_SEPARATOR.length) };
      }
    }
    if (next === null) break;
    rest = next;
  }
  return { picked, text: rest };
}

/** The note on an order line ("" when none / older API). */
export function lineKitchenNote(line: { kitchen_note?: string | null }): string {
  return normaliseKitchenNote(line.kitchen_note);
}

/** Local copy of the order with one line's note replaced (a note edit queued offline). */
export function withLineKitchenNote(order: Order, lineId: string, kitchenNote: string): Order {
  return {
    ...order,
    lines: order.lines.map((l) => (l.id === lineId ? { ...l, kitchen_note: kitchenNote } : l)),
  };
}
