import { describe, expect, it } from "vitest";

import {
  isPricedModifier,
  lineModifierNames,
  lineModifiers,
  nameWithModifiers,
} from "@/lib/lineModifiers";
import { addMoney, moneyUnits, multiplyMoney, unitsToMoney } from "@/lib/money";
import {
  clearGroup,
  groupError,
  groupRuleLabel,
  hasModifierCost,
  itemModifierGroups,
  modifiersTotal,
  orderedOptionIds,
  pickedIn,
  toggleOption,
  unitPriceWithModifiers,
  validateSelection,
  type ModifierSelection,
} from "@/lib/pos/modifiers";
import type { MenuItem, MenuModifierGroup } from "@/lib/pos/types";

const spice: MenuModifierGroup = {
  id: "g-spice",
  name: "Spice level",
  min_select: 1,
  max_select: 1,
  options: [
    { id: "o-mild", name: "Mild spice", price: "0.00" },
    { id: "o-med", name: "Medium spice", price: "0.00" },
    { id: "o-hot", name: "Extra spicy", price: "0.00" },
  ],
};

const addons: MenuModifierGroup = {
  id: "g-addons",
  name: "Add-ons",
  min_select: 0,
  max_select: 2,
  options: [
    { id: "o-cheese", name: "Extra cheese", price: "20.00" },
    { id: "o-egg", name: "Egg", price: "15.10" },
    { id: "o-chutney", name: "Extra chutney", price: "0.00" },
  ],
};

const groups = [spice, addons];

describe("money arithmetic (decimal-safe)", () => {
  it("parses decimal strings to exact units", () => {
    expect(moneyUnits("140.50")).toBe(1_405_000);
    expect(moneyUnits("0.1")).toBe(1_000);
    expect(moneyUnits(".5")).toBe(5_000);
    expect(moneyUnits("-2.25")).toBe(-22_500);
    expect(moneyUnits("1.00005")).toBe(10_001); // half-up beyond 4 dp
    expect(moneyUnits(12.5)).toBe(125_000);
  });

  it("treats blank and garbage as zero", () => {
    expect(moneyUnits("")).toBe(0);
    expect(moneyUnits(null)).toBe(0);
    expect(moneyUnits("abc")).toBe(0);
    expect(moneyUnits("1e3")).toBe(0);
    expect(moneyUnits(Number.NaN)).toBe(0);
  });

  it("adds without float drift", () => {
    expect(0.1 + 0.2).not.toBe(0.3);
    expect(addMoney("0.10", "0.20")).toBe("0.30");
    expect(addMoney("140", "20.00", "15.10")).toBe("175.10");
    expect(addMoney()).toBe("0.00");
  });

  it("multiplies by a whole quantity and keeps 3-dp currencies", () => {
    expect(multiplyMoney("19.99", 3)).toBe("59.97");
    expect(multiplyMoney("0.125", 2)).toBe("0.25");
    expect(multiplyMoney("1.125", 1)).toBe("1.125");
    expect(unitsToMoney(-5_000)).toBe("-0.50");
    expect(unitsToMoney(0)).toBe("0.00");
  });
});

describe("POS modifier rules", () => {
  it("ignores missing and empty groups (older API / cached menu)", () => {
    expect(itemModifierGroups({} as Pick<MenuItem, "modifier_groups">)).toEqual([]);
    expect(
      itemModifierGroups({ modifier_groups: [{ ...addons, options: [] }, spice] }),
    ).toEqual([spice]);
  });

  it("labels the rule", () => {
    expect(groupRuleLabel(spice)).toBe("Required · pick 1");
    expect(groupRuleLabel(addons)).toBe("Optional · up to 2");
    expect(groupRuleLabel({ min_select: 0, max_select: 1 })).toBe("Optional · pick 1");
    expect(groupRuleLabel({ min_select: 2, max_select: 2 })).toBe("Required · pick 2");
    expect(groupRuleLabel({ min_select: 1, max_select: 3 })).toBe("Required · pick 1–3");
  });

  it("single choice replaces the pick; multi toggles and stops at max", () => {
    let sel: ModifierSelection = {};
    sel = toggleOption(sel, spice, "o-mild");
    sel = toggleOption(sel, spice, "o-hot");
    expect(pickedIn(sel, spice)).toEqual(["o-hot"]);

    sel = toggleOption(sel, addons, "o-egg");
    sel = toggleOption(sel, addons, "o-cheese");
    const full = sel;
    sel = toggleOption(sel, addons, "o-chutney"); // over max → ignored
    expect(sel).toBe(full);
    sel = toggleOption(sel, addons, "o-egg"); // untick
    expect(pickedIn(sel, addons)).toEqual(["o-cheese"]);

    expect(toggleOption(sel, addons, "not-an-option")).toBe(sel);
    expect(pickedIn(clearGroup(sel, addons.id), addons)).toEqual([]);
  });

  it("validates with the server's wording, first group first", () => {
    const empty = validateSelection(groups, {});
    expect(empty.valid).toBe(false);
    expect(empty.message).toBe("Choose Spice level");
    expect(empty.errors).toEqual({ "g-spice": "Choose Spice level" });

    expect(groupError(addons, 3)).toBe("Pick at most 2 from Add-ons");
    expect(groupError({ ...addons, min_select: 2 }, 1)).toBe("Pick at least 2 from Add-ons");
    expect(groupError(addons, 0)).toBeNull();

    // Stale ids (option removed since the menu loaded) don't count as picks.
    expect(validateSelection(groups, { "g-spice": ["gone"] }).message).toBe("Choose Spice level");
    expect(validateSelection(groups, { "g-spice": ["o-med"] })).toEqual({
      valid: true,
      message: null,
      errors: {},
    });
  });

  it("orders ids by group link order, then option order (not tap order)", () => {
    const sel: ModifierSelection = {
      "g-addons": ["o-chutney", "o-cheese"],
      "g-spice": ["o-hot"],
      "g-unknown": ["x"],
    };
    expect(orderedOptionIds(groups, sel)).toEqual(["o-hot", "o-cheese", "o-chutney"]);
  });

  it("prices the unit incl. options with exact decimals", () => {
    const sel: ModifierSelection = { "g-spice": ["o-mild"], "g-addons": ["o-cheese", "o-egg"] };
    expect(modifiersTotal(groups, sel)).toBe("35.10");
    expect(unitPriceWithModifiers("120.20", groups, sel)).toBe("155.30");
    expect(hasModifierCost(groups, sel)).toBe(true);
    expect(hasModifierCost(groups, { "g-spice": ["o-mild"] })).toBe(false);
    expect(unitPriceWithModifiers("99.00", groups, {})).toBe("99.00");
  });
});

describe("line modifiers (display)", () => {
  it("normalises every API shape and a missing field", () => {
    expect(lineModifiers(undefined)).toEqual([]);
    expect(lineModifiers(null)).toEqual([]);
    expect(lineModifiers(["Extra cheese", "  ", "Mild spice"])).toEqual([
      { name: "Extra cheese", price: "0.00" },
      { name: "Mild spice", price: "0.00" },
    ]);
    expect(
      lineModifiers([
        { option_id: "o1", group_id: "g1", group_name: "Add-ons", name: "Extra cheese", price: "20.00" },
        { name: "No onion" },
      ]),
    ).toEqual([
      { name: "Extra cheese", price: "20.00" },
      { name: "No onion", price: "0.00" },
    ]);
    expect(lineModifierNames([{ name: "Egg", price: "15.00" }, "Mild spice"])).toEqual(["Egg", "Mild spice"]);
  });

  it("prices only when > 0 and builds distinguishable labels", () => {
    expect(isPricedModifier("0.00")).toBe(false);
    expect(isPricedModifier("0.01")).toBe(true);
    expect(isPricedModifier(undefined)).toBe(false);
    expect(nameWithModifiers("Masala Dosa", [{ name: "Extra cheese" }, "Mild spice"])).toBe(
      "Masala Dosa + Extra cheese + Mild spice",
    );
    expect(nameWithModifiers("Tea", [])).toBe("Tea");
  });
});
