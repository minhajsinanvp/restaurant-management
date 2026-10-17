"use client";

import { useId, type RefObject } from "react";

import { isPricedModifier } from "@/lib/lineModifiers";
import {
  clearGroup,
  groupRuleLabel,
  isRequiredGroup,
  isSingleChoice,
  pickedIn,
  toggleOption,
  type ModifierSelection,
} from "@/lib/pos/modifiers";
import type { MenuModifierGroup } from "@/lib/pos/types";

/**
 * Modifier groups in the add-item sheet (modifiers.md § POS UI): one fieldset per group,
 * radio chips for single choice (plus "None" when optional), checkbox chips for multi.
 * Native inputs keep arrow keys / Space working; number keys stay with the qty shortcut.
 */
export function ModifierPicker({
  groups,
  selection,
  errors,
  disabled,
  money,
  focusGroupId,
  firstInputRef,
  onChange,
}: {
  groups: readonly MenuModifierGroup[];
  selection: ModifierSelection;
  /** Unmet rule per group id (from `validateSelection`). */
  errors: Readonly<Record<string, string>>;
  disabled: boolean;
  money: (v: string | number | null | undefined) => string;
  /** Group whose first chip receives `firstInputRef` (initial focus). */
  focusGroupId?: string | null;
  firstInputRef?: RefObject<HTMLInputElement | null>;
  onChange: (next: ModifierSelection) => void;
}) {
  const baseId = useId();
  if (groups.length === 0) return null;

  return (
    <div className="mod-picker" data-mod-picker>
      {groups.map((group, gi) => {
        const single = isSingleChoice(group);
        const required = isRequiredGroup(group);
        const picked = pickedIn(selection, group);
        const atMax = !single && picked.length >= group.max_select;
        const unmet = Boolean(errors[group.id]);
        const name = `${baseId}-g${gi}`;
        const wantsFocusRef = focusGroupId === group.id;
        return (
          <fieldset key={group.id} className={`mod-group${unmet ? " is-unmet" : ""}`}>
            <legend className="mod-group__legend">
              <span className="mod-group__name">{group.name}</span>{" "}
              <span className={`mod-group__rule${required ? (unmet ? " is-required" : " is-met") : ""}`}>
                {groupRuleLabel(group)}
              </span>
            </legend>
            <div className="mod-chips">
              {single && !required ? (
                <label className="mod-chip">
                  <input
                    className="mod-chip__input"
                    type="radio"
                    name={name}
                    checked={picked.length === 0}
                    disabled={disabled}
                    onChange={() => onChange(clearGroup(selection, group.id))}
                  />
                  <span className="mod-chip__body">
                    <span className="mod-chip__name">None</span>
                  </span>
                </label>
              ) : null}
              {group.options.map((opt, oi) => {
                const checked = picked.includes(opt.id);
                return (
                  <label key={opt.id} className="mod-chip">
                    <input
                      ref={wantsFocusRef && oi === 0 ? firstInputRef : undefined}
                      className="mod-chip__input"
                      type={single ? "radio" : "checkbox"}
                      name={single ? name : undefined}
                      value={opt.id}
                      checked={checked}
                      required={single && required ? true : undefined}
                      disabled={disabled || (atMax && !checked)}
                      onChange={() => onChange(toggleOption(selection, group, opt.id))}
                    />
                    <span className="mod-chip__body">
                      <span className="mod-chip__name">{opt.name}</span>
                      {isPricedModifier(opt.price) ? (
                        <span className="mod-chip__price">+{money(opt.price)}</span>
                      ) : null}
                    </span>
                  </label>
                );
              })}
            </div>
          </fieldset>
        );
      })}
    </div>
  );
}
