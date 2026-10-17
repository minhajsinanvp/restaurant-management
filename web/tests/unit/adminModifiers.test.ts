import { describe, expect, it } from "vitest";

import {
  MODIFIER_LIMITS,
  draftFromGroup,
  groupDraftProblem,
  isValidModifierPrice,
  liveModifierGroups,
  newOptionsProblem,
  normaliseModifierPrice,
  optionLabel,
  optionProblem,
  sameIds,
  selectRule,
  toggleGroupId,
} from "@/lib/admin/modifierGroups";
import type { ModifierGroup, ModifierOption } from "@/lib/admin/types";

const opt = (over: Partial<ModifierOption>): ModifierOption => ({
  id: "o1",
  group_id: "g1",
  name: "Extra cheese",
  price: "20.00",
  is_active: true,
  sort_order: 0,
  ...over,
});

const group = (over: Partial<ModifierGroup>): ModifierGroup => ({
  id: "g1",
  name: "Add-ons",
  min_select: 0,
  max_select: 3,
  is_active: true,
  sort_order: 0,
  options: [opt({})],
  ...over,
});

describe("admin modifier rules", () => {
  it("maps required / pick up to N onto min_select / max_select", () => {
    expect(selectRule({ name: "x", required: false, maxSelect: "3" })).toEqual({ min_select: 0, max_select: 3 });
    expect(selectRule({ name: "x", required: true, maxSelect: "1" })).toEqual({ min_select: 1, max_select: 1 });
    // A stricter API-set minimum survives while it fits under the new maximum.
    expect(selectRule({ name: "x", required: true, maxSelect: "3" }, 2)).toEqual({ min_select: 2, max_select: 3 });
    expect(selectRule({ name: "x", required: true, maxSelect: "1" }, 2)).toEqual({ min_select: 1, max_select: 1 });
    // Garbage / out of range clamps to the contract limits.
    expect(selectRule({ name: "x", required: false, maxSelect: "" }).max_select).toBe(1);
    expect(selectRule({ name: "x", required: false, maxSelect: "99" }).max_select).toBe(MODIFIER_LIMITS.selectMax);
  });

  it("round-trips a group into the form", () => {
    expect(draftFromGroup(null)).toEqual({ name: "", required: false, maxSelect: "1" });
    expect(draftFromGroup(group({ min_select: 1, max_select: 2 }))).toEqual({
      name: "Add-ons",
      required: true,
      maxSelect: "2",
    });
  });

  it("validates the group form", () => {
    expect(groupDraftProblem({ name: " ", required: false, maxSelect: "1" }, 1)).toBe("Enter a group name");
    expect(groupDraftProblem({ name: "x".repeat(65), required: false, maxSelect: "1" }, 1)).toMatch(/too long/);
    expect(groupDraftProblem({ name: "Add-ons", required: false, maxSelect: "0" }, 1)).toMatch(/1 to 20/);
    expect(groupDraftProblem({ name: "Add-ons", required: false, maxSelect: "2.5" }, 1)).toMatch(/whole number/);
    expect(groupDraftProblem({ name: "Spice", required: true, maxSelect: "1" }, 0)).toBe(
      "A required group needs at least one option",
    );
    expect(groupDraftProblem({ name: "Spice", required: true, maxSelect: "1" }, 3)).toBeNull();
    expect(groupDraftProblem({ name: "Add-ons", required: false, maxSelect: "3" }, 0)).toBeNull();
  });

  it("validates option rows (price, names, duplicates, limits)", () => {
    expect(isValidModifierPrice("20")).toBe(true);
    expect(isValidModifierPrice("20.5")).toBe(true);
    expect(isValidModifierPrice("0.00")).toBe(true);
    expect(isValidModifierPrice("-1")).toBe(false);
    expect(isValidModifierPrice("1.005")).toBe(false);
    expect(isValidModifierPrice("abc")).toBe(false);
    expect(normaliseModifierPrice("  ")).toBe("0.00");
    expect(optionProblem({ name: "Egg", price: "" })).toBeNull();
    expect(optionProblem({ name: "", price: "1" })).toBe("Enter an option name");
    expect(optionProblem({ name: "Egg", price: "-2" })).toMatch(/0 or more/);
    expect(optionProblem({ name: "egg ", price: "1" }, ["Egg"])).toBe("egg is already in this group");
    expect(newOptionsProblem([{ name: "", price: "" }])).toBeNull();
    expect(
      newOptionsProblem([
        { name: "Mild spice", price: "" },
        { name: "MILD SPICE", price: "" },
      ]),
    ).toBe("MILD SPICE is already in this group");
    const many = Array.from({ length: 31 }, (_, i) => ({ name: `Opt ${i}`, price: "" }));
    expect(newOptionsProblem(many)).toMatch(/At most 30/);
  });

  it("keeps the item's groups in tick order, capped at 10", () => {
    expect(toggleGroupId(["a"], "b")).toEqual(["a", "b"]);
    expect(toggleGroupId(["a", "b", "c"], "b")).toEqual(["a", "c"]);
    const ten = Array.from({ length: 10 }, (_, i) => `g${i}`);
    expect(toggleGroupId(ten, "extra")).toEqual(ten);
    expect(sameIds(["a", "b"], ["a", "b"])).toBe(true);
    expect(sameIds(["a", "b"], ["b", "a"])).toBe(false);
    expect(sameIds([], [])).toBe(true);
  });

  it("counts live groups and labels options with the shop currency", () => {
    const groups = [
      group({ id: "live" }),
      group({ id: "off", is_active: false }),
      group({ id: "empty", options: [opt({ is_active: false })] }),
    ];
    expect(liveModifierGroups(groups).map((g) => g.id)).toEqual(["live"]);
    const money = (v: string) => `AED ${v}`;
    expect(optionLabel(opt({}), money)).toBe("Extra cheese +AED 20.00");
    expect(optionLabel(opt({ name: "No onion", price: "0.00" }), money)).toBe("No onion (free)");
  });
});
