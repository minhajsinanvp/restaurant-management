"use client";

import { useId, type RefObject } from "react";

import {
  buildKitchenNote,
  KITCHEN_NOTE_MAX,
  kitchenNoteLength,
  togglePreset,
  type KitchenNoteDraft,
} from "@/lib/pos/kitchenNotes";
import type { KitchenNote } from "@/lib/pos/types";

/**
 * Kitchen note section (kitchen-notes.md § POS UI): preset chips for this item (toggle
 * buttons, tap order kept), a free-text field with an 80-character counter, and a preview of
 * what the kitchen will get. Shared by the add-item sheet and the edit-note sheet.
 *
 * Enter in the text field runs the sheet's primary action (useDialog); number keys type into
 * the field instead of changing the quantity (AddItemSheet skips text fields).
 */
export function KitchenNotePicker({
  presets,
  draft,
  disabled,
  onChange,
  inputRef,
}: {
  /** Presets offered for this item, in order (`presetsForItem`). */
  presets: readonly KitchenNote[];
  draft: KitchenNoteDraft;
  disabled: boolean;
  onChange: (next: KitchenNoteDraft) => void;
  inputRef?: RefObject<HTMLInputElement | null>;
}) {
  const baseId = useId();
  const inputId = `${baseId}-text`;
  const counterId = `${baseId}-count`;
  const note = buildKitchenNote(draft.picked, draft.text);
  const len = kitchenNoteLength(note);
  const over = len > KITCHEN_NOTE_MAX;

  return (
    <fieldset className="kn-picker" data-kitchen-note>
      <legend className="mod-group__legend">
        <span className="mod-group__name">Kitchen note</span>{" "}
        <span className="mod-group__rule">Optional</span>
      </legend>
      {presets.length ? (
        <div className="kn-chips" role="group" aria-label="Quick notes">
          {presets.map((p) => {
            const on = draft.picked.includes(p.text);
            return (
              <button
                key={p.id}
                type="button"
                className="kn-chip"
                aria-pressed={on}
                disabled={disabled}
                onClick={() => onChange({ ...draft, picked: togglePreset(draft.picked, p.text) })}
              >
                {p.text}
              </button>
            );
          })}
        </div>
      ) : null}
      <div className="kn-text-row">
        <label htmlFor={inputId} className="sr-only">
          Note for the kitchen
        </label>
        <input
          ref={inputRef}
          id={inputId}
          type="text"
          className="kn-input"
          placeholder="Note for the kitchen"
          value={draft.text}
          maxLength={KITCHEN_NOTE_MAX}
          autoComplete="off"
          enterKeyHint="done"
          disabled={disabled}
          aria-describedby={counterId}
          aria-invalid={over || undefined}
          onChange={(e) => onChange({ ...draft, text: e.target.value })}
        />
        <span id={counterId} className={`kn-counter${over ? " is-over" : ""}`}>
          <span className="sr-only">Kitchen note length </span>
          {len}/{KITCHEN_NOTE_MAX}
        </span>
      </div>
      <p className={`kn-preview${note ? "" : " is-empty"}`}>
        {note ? (
          <>
            <span className="kn-preview__mark" aria-hidden="true">
              &gt;
            </span>{" "}
            <span className="sr-only">Kitchen gets: </span>
            {note}
          </>
        ) : presets.length ? (
          "No note — tap a chip or type one"
        ) : (
          "No note"
        )}
      </p>
    </fieldset>
  );
}
