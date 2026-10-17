"use client";

import { useId, useMemo, useRef, useState } from "react";

import { KitchenNotePicker } from "@/components/pos/KitchenNotePicker";
import { nameWithModifiers } from "@/lib/lineModifiers";
import {
  buildKitchenNote,
  kitchenNoteProblem,
  lineKitchenNote,
  parseKitchenNote,
  presetsForItem,
  type KitchenNoteDraft,
} from "@/lib/pos/kitchenNotes";
import { mutateOrQueue } from "@/lib/pos/offline/mutate";
import type { KitchenNote, MenuItem, Order, OrderLine } from "@/lib/pos/types";
import { useBackdropDismiss } from "@/lib/ui/useBackdropDismiss";
import { useDialog } from "@/lib/useDialog";

/** What the ticket applies after a save: the server's order, or a local patch (queued). */
export type KitchenNoteSaved =
  | { kind: "saved"; order: Order; message: string }
  | { kind: "queued" | "patched"; lineId: string; kitchenNote: string; message: string };

function isOrder(value: unknown): value is Order {
  return Boolean(value && typeof value === "object" && Array.isArray((value as Order).lines));
}

/**
 * Edit the kitchen note on a pending (not yet sent) ticket line (kitchen-notes.md § POS UI):
 * same chips + free text as the add sheet, prefilled from the line's note.
 *
 * Sends `POST /orders/lines/<id>/note/ { kitchen_note }` through the outbox (kind
 * `order.line_note`, scoped to the order so it replays after that ticket's earlier jobs).
 * Errors stay inside the sheet (ApiError messages carry "(Ref: <request_id>)").
 * Esc closes, Enter saves.
 */
export function KitchenNoteSheet({
  line,
  orderId,
  kitchenNotes,
  menuItem,
  onClose,
  onDone,
}: {
  line: OrderLine;
  orderId: string;
  /** Every preset; the sheet offers the ones for `menuItem`'s category. */
  kitchenNotes: readonly KitchenNote[] | null;
  /** The line's menu item (null when it left the menu → every-item presets only). */
  menuItem: Pick<MenuItem, "category"> | null;
  onClose: () => void;
  onDone: (saved: KitchenNoteSaved) => void;
}) {
  const titleId = useId();
  const subId = useId();
  const hintId = useId();
  const sheetRef = useRef<HTMLDivElement>(null);
  const presets = useMemo(() => presetsForItem(kitchenNotes, menuItem), [kitchenNotes, menuItem]);
  const current = lineKitchenNote(line);
  const fullName = nameWithModifiers(line.name_snapshot, line.modifiers);
  const qty = Number(line.quantity) || 0;

  const [draft, setDraft] = useState<KitchenNoteDraft>(() =>
    parseKitchenNote(
      current,
      presets.map((p) => p.text),
    ),
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useDialog(sheetRef, onClose, { canClose: !busy });
  const backdrop = useBackdropDismiss(onClose, !busy);

  const note = buildKitchenNote(draft.picked, draft.text);
  const problem = kitchenNoteProblem(note);
  const unchanged = note === current;
  const hint = problem ?? (unchanged ? "No change yet." : null);

  async function save() {
    if (busy || problem || unchanged) return;
    setBusy(true);
    setError(null);
    try {
      const result = await mutateOrQueue<Order>({
        path: `/orders/lines/${line.id}/note/`,
        method: "POST",
        body: { kitchen_note: note },
        kind: "order.line_note",
        scope: orderId,
      });
      const message = note ? `Note on ${fullName}: ${note}` : `Removed the note on ${fullName}`;
      if ("queued" in result && result.queued) {
        onDone({
          kind: "queued",
          lineId: line.id,
          kitchenNote: note,
          message: "Offline — note change queued. Syncs when online.",
        });
      } else if (isOrder(result.data)) {
        onDone({ kind: "saved", order: result.data, message });
      } else {
        onDone({ kind: "patched", lineId: line.id, kitchenNote: note, message });
      }
    } catch (err) {
      setError(err instanceof Error && err.message ? err.message : "Could not save the note. Try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="variant-sheet-backdrop" role="presentation" {...backdrop}>
      <div
        ref={sheetRef}
        className="variant-sheet panel kn-sheet"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={subId}
        aria-busy={busy || undefined}
        tabIndex={-1}
      >
        <h2 id={titleId} className="kn-sheet__title">
          Kitchen note
        </h2>
        <p id={subId} className="muted kn-sheet__sub">
          {qty}× {fullName} · not sent yet
        </p>
        <KitchenNotePicker presets={presets} draft={draft} disabled={busy} onChange={setDraft} />
        {error ? (
          <div className="add-sheet-error" role="alert">
            {error}
          </div>
        ) : null}
        {hint && !error ? (
          <p id={hintId} className={`kn-sheet__hint${problem ? " add-sheet-reason" : " muted"}`} role="status">
            {hint}
          </p>
        ) : null}
        <div className="kn-sheet__actions">
          <button type="button" className="btn btn-ghost" disabled={busy} onClick={onClose}>
            Cancel
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={busy || Boolean(problem) || unchanged}
            aria-describedby={hint && !error ? hintId : undefined}
            onClick={() => void save()}
            data-dialog-primary
          >
            {busy ? "Saving…" : note || !current ? "Save note" : "Remove note"}
          </button>
        </div>
      </div>
    </div>
  );
}
