"use client";

import { useId, useMemo, useState, type FormEvent } from "react";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminDrawer } from "@/components/admin/AdminDrawer";
import { ApiError } from "@/lib/admin/api";
import {
  KITCHEN_NOTE_LIMITS,
  createKitchenNote,
  formFromKitchenNote,
  kitchenNoteCreateBody,
  kitchenNoteFormProblem,
  kitchenNotePatch,
  kitchenNoteScopeLabel,
  toggleCategoryId,
  updateKitchenNote,
  type KitchenNoteForm,
} from "@/lib/admin/kitchenNotes";
import type { Category, KitchenNote } from "@/lib/admin/types";

/**
 * Add / edit one preset kitchen note (kitchen-notes.md § Admin UI): text (max 30), the
 * categories it is offered on (none ticked = every item) and its sort order.
 *
 * Mount with `key={note?.id ?? "new"}` so the form starts fresh per preset.
 */
export function KitchenNoteDrawer({
  note,
  notes,
  categories,
  canEdit,
  nextSortOrder,
  onClose,
  onChanged,
}: {
  /** null = create. */
  note: KitchenNote | null;
  /** Every preset (duplicate check + active limit). */
  notes: readonly KitchenNote[];
  categories: readonly Category[];
  canEdit: boolean;
  nextSortOrder: number;
  onClose: () => void;
  /** Reload presets after a successful write. */
  onChanged: () => Promise<void>;
}) {
  const uid = useId();
  const [form, setForm] = useState<KitchenNoteForm>(() => formFromKitchenNote(note, nextSortOrder));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const others = useMemo(() => notes.filter((n) => n.id !== note?.id), [notes, note]);
  const activeCount = notes.filter((n) => n.is_active).length;
  const problem = kitchenNoteFormProblem(form, { others, activeCount, editing: note });
  const locked = busy || !canEdit;
  const textLength = Array.from(form.text.trim()).length;

  // Active categories in menu order, plus any removed one this note still points at (so it
  // can be unticked).
  const choices = useMemo(
    () =>
      [...categories]
        .filter((c) => c.is_active || form.categoryIds.includes(c.id))
        .sort((a, b) => a.sort_order - b.sort_order || a.name.localeCompare(b.name)),
    [categories, form.categoryIds],
  );
  const scope = kitchenNoteScopeLabel({ category_ids: form.categoryIds }, categories);

  async function save(e: FormEvent) {
    e.preventDefault();
    if (locked) return;
    if (problem) {
      setError(problem);
      return;
    }
    const patch = note ? kitchenNotePatch(note, form) : null;
    if (patch && Object.keys(patch).length === 0) {
      onClose();
      return;
    }
    setBusy(true);
    setError(null);
    try {
      if (note && patch) await updateKitchenNote(note.id, patch);
      else await createKitchenNote(kitchenNoteCreateBody(form));
      await onChanged();
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : note ? "Could not save the note" : "Could not add the note");
    } finally {
      setBusy(false);
    }
  }

  return (
    <AdminDrawer
      open
      title={note ? `Edit · ${note.text}` : "Add kitchen note"}
      onClose={() => {
        if (!busy) onClose();
      }}
    >
      {!canEdit ? <p className="muted">Only owners and managers can change kitchen notes.</p> : null}
      {error ? (
        <div className="error" role="alert">
          {error}
        </div>
      ) : null}
      <form onSubmit={save} className="admin-kitchen-note-form">
        <div className="field">
          <label htmlFor={`${uid}-text`}>Note text</label>
          <input
            id={`${uid}-text`}
            value={form.text}
            maxLength={KITCHEN_NOTE_LIMITS.textMax}
            placeholder="Less spicy"
            autoComplete="off"
            disabled={locked}
            aria-describedby={`${uid}-text-hint`}
            onChange={(e) => setForm({ ...form, text: e.target.value })}
            required
          />
          <span id={`${uid}-text-hint`} className="muted admin-kitchen-note-hint">
            {textLength}/{KITCHEN_NOTE_LIMITS.textMax} · prints on the KOT exactly as typed.
          </span>
        </div>

        <fieldset className="admin-kitchen-note-cats">
          <legend>Offer on</legend>
          <p className="muted admin-kitchen-note-hint">
            Tick categories to offer this note only on their dishes (e.g. “No ice” on Beverages).
            Nothing ticked = every item.
          </p>
          {choices.length === 0 ? <p className="muted">No categories yet — offered on every item.</p> : null}
          {choices.map((c) => (
            <label key={c.id} className="admin-kitchen-note-cat">
              <input
                type="checkbox"
                checked={form.categoryIds.includes(c.id)}
                disabled={locked}
                onChange={() => setForm({ ...form, categoryIds: toggleCategoryId(form.categoryIds, c.id) })}
              />
              <span>
                {c.name}
                {c.is_active ? null : <span className="muted"> · hidden category</span>}
              </span>
            </label>
          ))}
          <p className="admin-kitchen-note-summary" aria-live="polite">
            Offered on: <strong>{scope}</strong>
          </p>
          {form.categoryIds.length > 0 ? (
            <AdminAction
              className="btn btn-ghost"
              icon="close"
              label="Offer on every item"
              showLabel
              disabled={locked}
              onClick={() => setForm({ ...form, categoryIds: [] })}
            />
          ) : null}
        </fieldset>

        <div className="field">
          <label htmlFor={`${uid}-sort`}>Sort order</label>
          <input
            id={`${uid}-sort`}
            type="number"
            inputMode="numeric"
            min={0}
            max={KITCHEN_NOTE_LIMITS.sortOrderMax}
            step={1}
            value={form.sortOrder}
            disabled={locked}
            aria-describedby={`${uid}-sort-hint`}
            onChange={(e) => setForm({ ...form, sortOrder: e.target.value })}
            required
          />
          <span id={`${uid}-sort-hint`} className="muted admin-kitchen-note-hint">
            Lower numbers come first on the POS; equal numbers sort A–Z.
          </span>
        </div>

        {problem && (form.text.trim() || note) ? (
          <p className="muted admin-modifier-hint" role="status">
            {problem}
          </p>
        ) : null}
        <div className="admin-kitchen-note-actions">
          <AdminAction
            type="submit"
            className="btn btn-primary"
            icon={note ? "save" : "plus"}
            label={note ? "Save note" : "Add note"}
            showLabel
            disabled={locked || Boolean(problem)}
          />
          <AdminAction
            className="btn btn-ghost"
            icon="close"
            label="Cancel"
            showLabel
            disabled={busy}
            onClick={onClose}
          />
        </div>
      </form>
    </AdminDrawer>
  );
}
