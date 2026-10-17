"use client";

import { MODIFIER_LIMITS, activeOptions, toggleGroupId } from "@/lib/admin/modifierGroups";
import type { ModifierGroup } from "@/lib/admin/types";
import { groupRuleLabel } from "@/lib/pos/modifiers";

/**
 * Item drawer: which modifier groups this dish asks for (modifiers.md § Admin UI). Tick order
 * is the order the POS shows them; saved with `PUT /catalog/items/<id>/modifier-groups/`.
 */
export function ItemModifierGroupsField({
  groups,
  value,
  disabled,
  onChange,
}: {
  /** Active groups (inactive ones are hidden from the POS anyway). */
  groups: readonly ModifierGroup[];
  /** Linked group ids in POS order. */
  value: readonly string[];
  disabled: boolean;
  onChange: (next: string[]) => void;
}) {
  const full = value.length >= MODIFIER_LIMITS.groupsPerItem;
  // `value` may hold links to removed groups (kept on save); number only the ones shown.
  const shown = value.filter((id) => groups.some((g) => g.id === id));
  const names = shown.map((id) => groups.find((g) => g.id === id)?.name);

  return (
    <fieldset className="admin-item-modifiers">
      <legend>Modifier groups</legend>
      <p className="muted admin-item-modifiers-hint">
        Tick in the order the cashier should be asked (first ticked = asked first).
        {full ? ` Up to ${MODIFIER_LIMITS.groupsPerItem} groups per item.` : ""}
      </p>
      {groups.map((g) => {
        const pos = shown.indexOf(g.id);
        const checked = pos >= 0;
        const empty = activeOptions(g).length === 0;
        return (
          <label key={g.id} className={`admin-item-modifier-row${checked ? " is-checked" : ""}`}>
            <input
              type="checkbox"
              checked={checked}
              disabled={disabled || (!checked && (full || empty))}
              onChange={() => onChange(toggleGroupId(value, g.id))}
            />
            <span className="admin-item-modifier-text">
              <span>{g.name}</span>
              <span className="muted">
                {" "}
                · {groupRuleLabel(g)}
                {empty ? " · add options first" : ` · ${activeOptions(g).length} options`}
              </span>
            </span>
            {checked ? (
              <span className="admin-item-modifier-order">
                <span className="sr-only">asked </span>#{pos + 1}
              </span>
            ) : null}
          </label>
        );
      })}
      {names.length > 1 ? (
        <p className="muted admin-item-modifiers-hint">POS asks: {names.join(" → ")}</p>
      ) : null}
    </fieldset>
  );
}
