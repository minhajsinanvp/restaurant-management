"use client";

import { useEffect, useId, useMemo, useRef, useState } from "react";

import { KitchenNotePicker } from "@/components/pos/KitchenNotePicker";
import { ModifierPicker } from "@/components/pos/ModifierPicker";
import { isPromotionOn, promoteSwitchHint, type Promotion } from "@/lib/menuPromotion";
import { addMoney, moneyUnits, multiplyMoney } from "@/lib/money";
import {
  buildKitchenNote,
  EMPTY_KITCHEN_NOTE_DRAFT,
  kitchenNoteProblem,
  presetsForItem,
  type KitchenNoteDraft,
} from "@/lib/pos/kitchenNotes";
import {
  isRequiredGroup,
  itemModifierGroups,
  modifiersTotal,
  orderedOptionIds,
  validateSelection,
  type ModifierSelection,
} from "@/lib/pos/modifiers";
import type { KitchenNote, MenuItem } from "@/lib/pos/types";
import { useBackdropDismiss } from "@/lib/ui/useBackdropDismiss";
import { DIALOG_PRIMARY_ATTR, useDialog } from "@/lib/useDialog";

/** Quantity key for a plain / one-size item (multi-size items key by variant id). */
export const SINGLE_QTY_KEY = "_";

/** Typing target: number / +/− keys belong to the field, not the quantity shortcut. */
function isTextEntry(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  if (target.isContentEditable || target.tagName === "TEXTAREA") return true;
  return (
    target instanceof HTMLInputElement &&
    !["button", "checkbox", "radio", "submit", "reset", "file"].includes(target.type)
  );
}

/** Owner / manager's Promote this item switch on the sheet (promote-item.md § Web POS). */
export type SheetPromote = {
  /** The item's promotion as the tile shows it (on only while `ends_at` is ahead), else null. */
  promotion: Promotion | null;
  /** Switch it; resolves to the error text, or null when saved. Never adds or closes. */
  onChange: (next: boolean) => Promise<string | null>;
};

/**
 * Add-item sheet: modifier groups (if the item has any), the kitchen note (preset chips +
 * free text, kitchen-notes.md), then a qty stepper (+ quick 1–6 chips) for plain items, or a
 * stepper per size. The chosen modifiers and the note apply to every size. Owners / managers
 * also get the Promote this item switch above the buttons (`promote`).
 * Keyboard: Enter adds (also from a modifier chip or the note field) once every required
 * group is picked, Esc cancels, 1–9 set the quantity and +/− change it (plain items, not
 * while typing in the note field), arrows/Space pick chips.
 */
export function AddItemSheet({
  item,
  qtys,
  busy,
  money,
  error,
  kitchenNotes,
  promote,
  onSetQty,
  onConfirm,
  onCancel,
}: {
  item: MenuItem;
  qtys: Record<string, number>;
  busy: boolean;
  money: (v: string | number | null | undefined) => string;
  /** Last add error (e.g. the API rejected a stale modifier) — shown inside the sheet. */
  error?: string | null;
  /**
   * Every preset kitchen note (the sheet picks this item's). null / missing = older API →
   * no Kitchen note section; [] = free text only.
   */
  kitchenNotes?: readonly KitchenNote[] | null;
  /** Owner / manager only; missing / null = no switch (cashiers and waiters). */
  promote?: SheetPromote | null;
  onSetQty: (key: string, qty: number) => void;
  /**
   * Called with `modifier_option_ids` in server order ([] when the item has none) and the
   * kitchen note (`preset1, preset2 · free text`; "" when none).
   */
  onConfirm: (modifierOptionIds: string[], kitchenNote: string) => void;
  onCancel: () => void;
}) {
  const titleId = useId();
  const reasonId = useId();
  const promoteHintId = useId();
  const sheetRef = useRef<HTMLDivElement>(null);
  const addRef = useRef<HTMLButtonElement>(null);
  const firstPlusRef = useRef<HTMLButtonElement>(null);
  const firstChipRef = useRef<HTMLInputElement>(null);
  const multi = item.variants.length > 1;

  const groups = useMemo(() => itemModifierGroups(item), [item]);
  const [selection, setSelection] = useState<ModifierSelection>({});
  const check = useMemo(() => validateSelection(groups, selection), [groups, selection]);
  const extra = useMemo(() => modifiersTotal(groups, selection), [groups, selection]);
  const extraPriced = moneyUnits(extra) > 0;

  const showNotes = Array.isArray(kitchenNotes);
  const notePresets = useMemo(() => presetsForItem(kitchenNotes, item), [kitchenNotes, item]);
  const [noteDraft, setNoteDraft] = useState<KitchenNoteDraft>(EMPTY_KITCHEN_NOTE_DRAFT);
  const kitchenNote = showNotes ? buildKitchenNote(noteDraft.picked, noteDraft.text) : "";
  const noteProblem = showNotes ? kitchenNoteProblem(kitchenNote) : null;

  // Initial focus (read once by useDialog): the first required group when there is one,
  // so arrows pick straight away; otherwise the first size stepper / the Add button.
  const [focusGroupId] = useState(() => groups.find(isRequiredGroup)?.id ?? null);
  useDialog(sheetRef, onCancel, {
    initialFocus: focusGroupId ? firstChipRef : multi ? firstPlusRef : addRef,
    canClose: !busy,
  });
  const backdrop = useBackdropDismiss(onCancel, !busy);

  const promoteOn = isPromotionOn(promote?.promotion);
  const [promoteBusy, setPromoteBusy] = useState(false);
  const [promoteError, setPromoteError] = useState<string | null>(null);
  const sheetLive = useRef(true);
  useEffect(() => {
    sheetLive.current = true;
    return () => {
      sheetLive.current = false;
    };
  }, []);

  async function switchPromote(next: boolean) {
    if (!promote || promoteBusy) return;
    setPromoteBusy(true);
    setPromoteError(null);
    const err = await promote.onChange(next);
    if (!sheetLive.current) return;
    setPromoteBusy(false);
    setPromoteError(err);
  }

  const single = qtys[SINGLE_QTY_KEY] ?? 1;
  const total = multi
    ? item.variants.reduce((sum, v) => sum + (qtys[v.id] ?? 0), 0)
    : qtys[SINGLE_QTY_KEY] ?? 0;
  const canAdd = !busy && total >= 1 && check.valid && !noteProblem;
  // Top-down like the sheet: modifier groups first, then the note, then sizes.
  const reason = busy
    ? null
    : check.message ?? noteProblem ?? (multi && total < 1 ? "Set quantity on at least one size" : null);
  // Without modifier groups the old sheet shows no reason line — except for a note too long.
  const showReason = Boolean(reason) && (groups.length > 0 || reason === noteProblem);

  const singlePrice = item.variants.length === 1 ? item.variants[0].price : item.base_price;
  const unitPrice = addMoney(singlePrice, extra);
  const previewTotal = multi
    ? addMoney(...item.variants.map((v) => multiplyMoney(addMoney(v.price, extra), qtys[v.id] ?? 0)))
    : multiplyMoney(unitPrice, single);

  // Number keys for fast counter entry (plain items only; not while typing in the note
  // field), and Enter on a modifier chip (native radios/checkboxes ignore Enter; useDialog
  // skips them).
  const keyState = useRef({ multi, single, busy, onSetQty });
  useEffect(() => {
    keyState.current = { multi, single, busy, onSetQty };
  });
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      const st = keyState.current;
      if (st.busy || e.defaultPrevented) return;
      if (e.ctrlKey || e.metaKey || e.altKey || e.isComposing) return;
      const root = sheetRef.current;
      const target = e.target as Node | null;
      if (root && target && target !== document.body && !root.contains(target)) return;
      if (e.key === "Enter") {
        if (e.repeat || e.shiftKey || !root) return;
        const chip = target instanceof HTMLInputElement && target.closest("[data-mod-picker]");
        if (!chip) return;
        e.preventDefault();
        const primary = root.querySelector<HTMLButtonElement>(`[${DIALOG_PRIMARY_ATTR}]`);
        if (primary && !primary.disabled) primary.click();
        return;
      }
      if (st.multi || isTextEntry(target)) return;
      if (/^[1-9]$/.test(e.key)) {
        e.preventDefault();
        st.onSetQty(SINGLE_QTY_KEY, Number(e.key));
      } else if (e.key === "+" || e.key === "=") {
        e.preventDefault();
        st.onSetQty(SINGLE_QTY_KEY, Math.min(99, st.single + 1));
      } else if (e.key === "-" || e.key === "_") {
        e.preventDefault();
        st.onSetQty(SINGLE_QTY_KEY, Math.max(1, st.single - 1));
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const hint = groups.length
    ? multi
      ? "Choose options, then set qty per size (options apply to every size)"
      : "Choose options, then set quantity"
    : multi
      ? "Set qty per size (Half and Full are separate)"
      : "Set quantity, then add";

  return (
    <div className="variant-sheet-backdrop" role="presentation" {...backdrop}>
      <div
        ref={sheetRef}
        className="variant-sheet panel"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
      >
        <h2 id={titleId} style={{ marginTop: 0 }}>
          {item.name}
        </h2>
        <p className="muted" style={{ marginTop: "-0.35rem" }}>
          {hint}
        </p>
        <ModifierPicker
          groups={groups}
          selection={selection}
          errors={check.errors}
          disabled={busy}
          money={money}
          focusGroupId={focusGroupId}
          firstInputRef={firstChipRef}
          onChange={setSelection}
        />
        {showNotes ? (
          <KitchenNotePicker presets={notePresets} draft={noteDraft} disabled={busy} onChange={setNoteDraft} />
        ) : null}
        {multi ? (
          <div className="variant-choices">
            {item.variants.map((v, idx) => {
              const qty = qtys[v.id] ?? 0;
              return (
                <div key={v.id} className="variant-qty-row">
                  <div className="variant-qty-meta">
                    <span>{v.name}</span>
                    <strong>
                      {money(extraPriced ? addMoney(v.price, extra) : v.price)}
                      {extraPriced ? <span className="variant-qty-incl"> incl. options</span> : null}
                    </strong>
                  </div>
                  <div className="qty-row qty-row--inline" role="group" aria-label={`${v.name} quantity`}>
                    <button
                      type="button"
                      className="qty-step"
                      disabled={busy || qty <= 0}
                      aria-label={`Decrease ${v.name} quantity`}
                      onClick={() => onSetQty(v.id, qty - 1)}
                    >
                      −
                    </button>
                    <span className="qty-value" aria-live="polite">
                      {qty}
                    </span>
                    <button
                      ref={idx === 0 ? firstPlusRef : undefined}
                      type="button"
                      className="qty-step"
                      disabled={busy || qty >= 99}
                      aria-label={`Increase ${v.name} quantity`}
                      onClick={() => onSetQty(v.id, qty + 1)}
                    >
                      +
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        ) : (
          <>
            <p className="muted" style={{ marginTop: "0.65rem" }}>
              {item.variants.length === 1
                ? `${item.variants[0].name} · ${money(item.variants[0].price)}`
                : money(item.base_price)}
            </p>
            <div className="qty-row" role="group" aria-label="Quantity">
              <button
                type="button"
                className="qty-step"
                disabled={busy || single <= 1}
                aria-label="Decrease quantity"
                onClick={() => onSetQty(SINGLE_QTY_KEY, Math.max(1, single - 1))}
              >
                −
              </button>
              <span className="qty-value" aria-live="polite">
                {single}
              </span>
              <button
                type="button"
                className="qty-step"
                disabled={busy || single >= 99}
                aria-label="Increase quantity"
                onClick={() => onSetQty(SINGLE_QTY_KEY, Math.min(99, single + 1))}
              >
                +
              </button>
            </div>
            <div className="qty-chips" role="group" aria-label="Quick quantity">
              {[1, 2, 3, 4, 5, 6].map((n) => (
                <button
                  key={n}
                  type="button"
                  className={`qty-chip${single === n ? " is-active" : ""}`}
                  aria-pressed={single === n}
                  disabled={busy}
                  onClick={() => onSetQty(SINGLE_QTY_KEY, n)}
                >
                  {n}
                </button>
              ))}
            </div>
          </>
        )}
        {promote ? (
          <div className={`add-sheet-promo${promoteOn ? " is-on" : ""}`}>
            <label className="add-sheet-promo__row">
              <input
                type="checkbox"
                role="switch"
                className="add-sheet-promo__input"
                checked={promoteOn}
                aria-checked={promoteOn}
                aria-describedby={promoteHintId}
                aria-busy={promoteBusy || undefined}
                disabled={busy}
                onChange={(e) => void switchPromote(e.target.checked)}
              />
              <span className="add-sheet-promo__track" aria-hidden="true">
                <span className="add-sheet-promo__thumb" />
              </span>
              <span className="add-sheet-promo__text">
                <strong>Promote this item</strong>
                <small id={promoteHintId}>
                  {promoteSwitchHint(promoteOn, promoteBusy || !promote.promotion?.id ? null : promote.promotion)}
                </small>
              </span>
            </label>
            {promoteError ? (
              <p className="add-sheet-promo__error" role="alert">
                {promoteError}
              </p>
            ) : null}
          </div>
        ) : null}
        <div className={groups.length || showNotes ? "add-sheet-footer is-sticky" : "add-sheet-footer"}>
          {groups.length ? (
            <p className="add-sheet-preview" aria-live="polite">
              {multi ? (
                <span>{total > 0 ? `${total} item${total === 1 ? "" : "s"}` : "No sizes yet"}</span>
              ) : (
                <span>
                  {money(unitPrice)} × {single}
                  {extraPriced ? <span className="muted"> (incl. {money(extra)} options)</span> : null}
                </span>
              )}
              <strong>{money(previewTotal)}</strong>
            </p>
          ) : null}
          {error ? (
            <div className="add-sheet-error" role="alert">
              {error}
            </div>
          ) : null}
          {showReason ? (
            <p id={reasonId} className="add-sheet-reason" role="status">
              {reason}
            </p>
          ) : null}
          <div style={{ display: "flex", gap: "0.5rem" }}>
            <button type="button" className="btn btn-ghost" style={{ flex: 1 }} disabled={busy} onClick={onCancel}>
              Cancel
            </button>
            <button
              ref={addRef}
              type="button"
              className="btn btn-primary"
              style={{ flex: 1 }}
              disabled={!canAdd}
              aria-describedby={showReason ? reasonId : undefined}
              onClick={() => onConfirm(orderedOptionIds(groups, selection), kitchenNote)}
              data-dialog-primary
            >
              Add{total > 0 ? ` ${total}×` : ""}
              <span className="kbd-hint" aria-hidden="true">
                Enter
              </span>
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
