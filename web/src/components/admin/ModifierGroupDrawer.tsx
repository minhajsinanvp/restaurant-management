"use client";

import { useId, useState, type FormEvent } from "react";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminDrawer } from "@/components/admin/AdminDrawer";
import { ApiError } from "@/lib/admin/api";
import {
  MODIFIER_LIMITS,
  activeOptions,
  createModifierGroup,
  createModifierOption,
  deactivateModifierOption,
  draftFromGroup,
  groupDraftProblem,
  newOptionsProblem,
  normaliseModifierPrice,
  optionProblem,
  selectRule,
  updateModifierGroup,
  updateModifierOption,
  type GroupDraft,
  type NewOptionDraft,
} from "@/lib/admin/modifierGroups";
import type { ModifierGroup } from "@/lib/admin/types";
import { currencySymbol, formatCurrency } from "@/lib/money";

type OptionEdit = { name: string; price: string };

function errorText(err: unknown, fallback: string): string {
  return err instanceof ApiError ? err.message : fallback;
}

/**
 * Create / edit one modifier group (modifiers.md § Admin UI). New groups are created in one
 * POST with their options; on an existing group each option saves on its own (add, rename,
 * reprice, remove, restore), so one bad row never loses the rest.
 *
 * Mount with `key={group?.id ?? "new"}` so drafts start fresh per group; pass the latest
 * `group` after every reload (rows without a local edit show the server values).
 */
export function ModifierGroupDrawer({
  open,
  group,
  currency,
  canEdit,
  nextSortOrder,
  onClose,
  onChanged,
}: {
  open: boolean;
  /** null = create. */
  group: ModifierGroup | null;
  currency: string;
  canEdit: boolean;
  nextSortOrder: number;
  onClose: () => void;
  /** Reload groups (and items) after any successful write. */
  onChanged: () => Promise<void>;
}) {
  const uid = useId();
  const money = (v: string | number | null | undefined) => formatCurrency(v, currency);
  const symbol = currencySymbol(currency);
  const [draft, setDraft] = useState<GroupDraft>(() => draftFromGroup(group));
  const [newRows, setNewRows] = useState<NewOptionDraft[]>([{ name: "", price: "" }]);
  const [edits, setEdits] = useState<Record<string, OptionEdit>>({});
  const [addRow, setAddRow] = useState<NewOptionDraft>({ name: "", price: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const isNew = !group;
  const live = group ? activeOptions(group) : [];
  const removed = group ? group.options.filter((o) => !o.is_active) : [];
  const filledNewRows = newRows.filter((r) => r.name.trim() || r.price.trim());
  const optionCount = isNew ? filledNewRows.length : live.length;
  const previousMin = group?.min_select ?? 0;
  const formProblem = groupDraftProblem(draft, optionCount, previousMin) ?? (isNew ? newOptionsProblem(newRows) : null);
  const locked = busy || !canEdit;

  async function run(action: () => Promise<unknown>, fallback: string): Promise<boolean> {
    setBusy(true);
    setError(null);
    try {
      await action();
      await onChanged();
      return true;
    } catch (err) {
      setError(errorText(err, fallback));
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function saveGroup(e: FormEvent) {
    e.preventDefault();
    if (formProblem) {
      setError(formProblem);
      return;
    }
    const rule = selectRule(draft, previousMin);
    if (!group) {
      const ok = await run(
        () =>
          createModifierGroup({
            name: draft.name.trim(),
            ...rule,
            sort_order: nextSortOrder,
            options: filledNewRows.map((r, i) => ({
              name: r.name.trim(),
              price: normaliseModifierPrice(r.price),
              sort_order: i,
            })),
          }),
        "Could not create the group",
      );
      if (ok) onClose();
      return;
    }
    const patch: Parameters<typeof updateModifierGroup>[1] = {};
    if (draft.name.trim() !== group.name) patch.name = draft.name.trim();
    if (rule.min_select !== group.min_select) patch.min_select = rule.min_select;
    if (rule.max_select !== group.max_select) patch.max_select = rule.max_select;
    if (Object.keys(patch).length === 0) {
      onClose();
      return;
    }
    const ok = await run(() => updateModifierGroup(group.id, patch), "Could not save the group");
    if (ok) onClose();
  }

  function editOf(id: string, fallback: OptionEdit): OptionEdit {
    return edits[id] ?? fallback;
  }

  async function saveOption(id: string, original: OptionEdit) {
    const edit = editOf(id, original);
    const taken = live.filter((o) => o.id !== id).map((o) => o.name);
    const problem = optionProblem(edit, taken);
    if (problem) {
      setError(problem);
      return;
    }
    const patch: Parameters<typeof updateModifierOption>[1] = {};
    if (edit.name.trim() !== original.name) patch.name = edit.name.trim();
    const price = normaliseModifierPrice(edit.price);
    if (Number(price) !== Number(original.price)) patch.price = price;
    if (Object.keys(patch).length === 0) return;
    const ok = await run(() => updateModifierOption(id, patch), "Could not save the option");
    if (ok) {
      setEdits((prev) => {
        const next = { ...prev };
        delete next[id];
        return next;
      });
    }
  }

  async function addOption(e: FormEvent) {
    e.preventDefault();
    if (!group) return;
    const problem =
      live.length >= MODIFIER_LIMITS.optionsPerGroup
        ? `At most ${MODIFIER_LIMITS.optionsPerGroup} options per group`
        : optionProblem(addRow, live.map((o) => o.name));
    if (problem) {
      setError(problem);
      return;
    }
    const ok = await run(
      () =>
        createModifierOption(group.id, {
          name: addRow.name.trim(),
          price: normaliseModifierPrice(addRow.price),
          sort_order: group.options.length,
        }),
      "Could not add the option",
    );
    if (ok) setAddRow({ name: "", price: "" });
  }

  const singleChoice = Number(draft.maxSelect) === 1;

  return (
    <AdminDrawer
      open={open}
      title={group ? `Edit · ${group.name}` : "Add modifier group"}
      onClose={() => {
        if (!busy) onClose();
      }}
      wide
    >
      {!canEdit ? (
        <p className="muted">Only owners and managers can change modifiers.</p>
      ) : null}
      {error ? (
        <div className="error" role="alert">
          {error}
        </div>
      ) : null}
      <form onSubmit={saveGroup} className="admin-modifier-form">
        <div className="field">
          <label htmlFor={`${uid}-name`}>Group name</label>
          <input
            id={`${uid}-name`}
            value={draft.name}
            maxLength={MODIFIER_LIMITS.nameMax}
            placeholder="Spice level"
            disabled={locked}
            onChange={(e) => setDraft({ ...draft, name: e.target.value })}
            required
          />
        </div>
        <fieldset className="admin-modifier-choice">
          <legend>Does the cashier have to choose?</legend>
          <label>
            <input
              type="radio"
              name={`${uid}-required`}
              checked={!draft.required}
              disabled={locked}
              onChange={() => setDraft({ ...draft, required: false })}
            />
            Optional (can skip)
          </label>
          <label>
            <input
              type="radio"
              name={`${uid}-required`}
              checked={draft.required}
              disabled={locked}
              onChange={() => setDraft({ ...draft, required: true })}
            />
            Required (must pick before adding)
          </label>
        </fieldset>
        <div className="field">
          <label htmlFor={`${uid}-max`}>Pick up to</label>
          <input
            id={`${uid}-max`}
            type="number"
            inputMode="numeric"
            min={1}
            max={MODIFIER_LIMITS.selectMax}
            step={1}
            value={draft.maxSelect}
            disabled={locked}
            aria-describedby={`${uid}-max-hint`}
            onChange={(e) => setDraft({ ...draft, maxSelect: e.target.value })}
            required
          />
          <span id={`${uid}-max-hint`} className="muted" style={{ fontSize: "0.85rem" }}>
            {singleChoice
              ? "1 = one choice only (like spice level)."
              : "The cashier can tick several (like add-ons)."}
          </span>
        </div>

        {isNew ? (
          <fieldset className="admin-modifier-options-edit">
            <legend>Options</legend>
            <p className="muted" style={{ fontSize: "0.85rem", marginTop: 0 }}>
              Each name prints alone on the KOT, so make it clear without the group (“Mild
              spice”, not “Mild”). Leave the price empty for a free choice.
            </p>
            {newRows.map((row, i) => (
              <div key={i} className="admin-modifier-option-row">
                <div className="field">
                  <label htmlFor={`${uid}-new-${i}-name`}>Option {i + 1}</label>
                  <input
                    id={`${uid}-new-${i}-name`}
                    value={row.name}
                    maxLength={MODIFIER_LIMITS.nameMax}
                    placeholder={i === 0 ? "Extra cheese" : ""}
                    disabled={locked}
                    onChange={(e) =>
                      setNewRows((rows) => rows.map((r, j) => (j === i ? { ...r, name: e.target.value } : r)))
                    }
                  />
                </div>
                <div className="field admin-modifier-price">
                  <label htmlFor={`${uid}-new-${i}-price`}>Price ({symbol})</label>
                  <input
                    id={`${uid}-new-${i}-price`}
                    value={row.price}
                    inputMode="decimal"
                    placeholder="0.00"
                    disabled={locked}
                    onChange={(e) =>
                      setNewRows((rows) => rows.map((r, j) => (j === i ? { ...r, price: e.target.value } : r)))
                    }
                  />
                </div>
                <AdminAction
                  className="btn btn-ghost"
                  icon="trash"
                  label={`Remove option ${i + 1}`}
                  disabled={locked || newRows.length === 1}
                  onClick={() => setNewRows((rows) => rows.filter((_, j) => j !== i))}
                />
              </div>
            ))}
            <AdminAction
              className="btn btn-ghost"
              icon="plus"
              label="Add another option"
              showLabel
              disabled={locked || newRows.length >= MODIFIER_LIMITS.optionsPerGroup}
              onClick={() => setNewRows((rows) => [...rows, { name: "", price: "" }])}
            />
          </fieldset>
        ) : null}

        {formProblem && (draft.name.trim() || !isNew) ? (
          <p className="muted admin-modifier-hint" role="status">
            {formProblem}
          </p>
        ) : null}
        <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", marginTop: "0.75rem" }}>
          <AdminAction
            type="submit"
            className="btn btn-primary"
            icon={isNew ? "plus" : "save"}
            label={isNew ? "Create group" : "Save group"}
            showLabel
            disabled={locked || Boolean(formProblem)}
          />
          <AdminAction
            className="btn btn-ghost"
            icon="close"
            label={isNew ? "Cancel" : "Done"}
            showLabel
            disabled={busy}
            onClick={onClose}
          />
        </div>
      </form>

      {!isNew ? (
        <section className="admin-modifier-options-edit" aria-labelledby={`${uid}-opts`}>
          <h3 id={`${uid}-opts`}>Options</h3>
          <p className="muted" style={{ fontSize: "0.85rem", marginTop: 0 }}>
            Each change saves on its own. Names print alone on the KOT (“Mild spice”, not
            “Mild”).
          </p>
          {live.length === 0 ? (
            <p className="muted">No options yet — the POS hides this group until it has one.</p>
          ) : null}
          {live.map((o) => {
            const original = { name: o.name, price: o.price };
            const edit = editOf(o.id, original);
            const dirty =
              edit.name.trim() !== o.name || Number(normaliseModifierPrice(edit.price)) !== Number(o.price);
            return (
              <div key={o.id} className="admin-modifier-option-row">
                <div className="field">
                  <label htmlFor={`${uid}-${o.id}-name`}>Option name</label>
                  <input
                    id={`${uid}-${o.id}-name`}
                    value={edit.name}
                    maxLength={MODIFIER_LIMITS.nameMax}
                    disabled={locked}
                    onChange={(e) => setEdits((prev) => ({ ...prev, [o.id]: { ...edit, name: e.target.value } }))}
                  />
                </div>
                <div className="field admin-modifier-price">
                  <label htmlFor={`${uid}-${o.id}-price`}>Price ({symbol})</label>
                  <input
                    id={`${uid}-${o.id}-price`}
                    value={edit.price}
                    inputMode="decimal"
                    disabled={locked}
                    onChange={(e) => setEdits((prev) => ({ ...prev, [o.id]: { ...edit, price: e.target.value } }))}
                  />
                </div>
                <AdminAction
                  className="btn btn-secondary"
                  icon="save"
                  label={`Save · ${o.name}`}
                  disabled={locked || !dirty}
                  onClick={() => void saveOption(o.id, original)}
                />
                <AdminAction
                  className="btn btn-danger"
                  icon="trash"
                  label={`Remove · ${o.name}`}
                  disabled={locked}
                  onClick={() =>
                    void run(() => deactivateModifierOption(o.id), "Could not remove the option")
                  }
                />
              </div>
            );
          })}
          <form onSubmit={addOption} className="admin-modifier-option-row admin-modifier-add">
            <div className="field">
              <label htmlFor={`${uid}-add-name`}>New option</label>
              <input
                id={`${uid}-add-name`}
                value={addRow.name}
                maxLength={MODIFIER_LIMITS.nameMax}
                placeholder="Extra cheese"
                disabled={locked}
                onChange={(e) => setAddRow({ ...addRow, name: e.target.value })}
              />
            </div>
            <div className="field admin-modifier-price">
              <label htmlFor={`${uid}-add-price`}>Price ({symbol})</label>
              <input
                id={`${uid}-add-price`}
                value={addRow.price}
                inputMode="decimal"
                placeholder="0.00"
                disabled={locked}
                onChange={(e) => setAddRow({ ...addRow, price: e.target.value })}
              />
            </div>
            <AdminAction
              type="submit"
              className="btn btn-primary"
              icon="plus"
              label="Add option"
              showLabel
              disabled={locked || !addRow.name.trim()}
            />
          </form>
          {removed.length ? (
            <div className="admin-modifier-removed">
              <h4>Removed options</h4>
              <ul>
                {removed.map((o) => (
                  <li key={o.id}>
                    <span>
                      {o.name} <span className="muted">· {money(o.price)}</span>
                    </span>
                    <AdminAction
                      className="btn btn-ghost"
                      icon="refresh"
                      label={`Restore · ${o.name}`}
                      showLabel
                      disabled={locked}
                      onClick={() =>
                        void run(
                          () => updateModifierOption(o.id, { is_active: true }),
                          "Could not restore the option",
                        )
                      }
                    />
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </section>
      ) : null}
    </AdminDrawer>
  );
}
