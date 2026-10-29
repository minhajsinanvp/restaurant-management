// Admin → Menu → Variants: the variant save body and the "Short name" box (2026-10-30). The bill
// prints the short name after the item, "CHICKEN BIRIYANI (Q)"; "" = the first letter.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

import {
  recipeShareValue,
  VARIANT_SHORT_NAME_MAX,
  variantSaveBody,
  variantShortNameFallback,
  variantShortNameValue,
} from "@/lib/admin/variantBody";

const DRAFT = { name: " Quarter ", price: "160.00", share: "0.25", shortName: " Q " };

describe("variantSaveBody", () => {
  it("new variant: name, price, recipe share, short name and its place in the list", () => {
    expect(variantSaveBody(DRAFT, 2)).toEqual({
      name: "Quarter",
      price: "160.00",
      recipe_share: "0.25",
      short_name: "Q",
      sort_order: 2,
    });
  });

  it("edit: no sort_order; an empty box sends short_name \"\" (not set)", () => {
    const body = variantSaveBody({ ...DRAFT, shortName: "   " });
    expect(body).toEqual({ name: "Quarter", price: "160.00", recipe_share: "0.25", short_name: "" });
    expect(body).not.toHaveProperty("sort_order");
  });

  it("keeps what the owner typed, at most 6 characters", () => {
    expect(VARIANT_SHORT_NAME_MAX).toBe(6);
    expect(variantShortNameValue("Qtr")).toBe("Qtr");
    expect(variantShortNameValue("1/2 plate")).toBe("1/2 pl");
    expect(variantShortNameValue("")).toBe("");
  });

  it("recipe share: blank or not a positive number is the whole recipe", () => {
    expect(recipeShareValue("0.5")).toBe("0.5");
    expect(recipeShareValue("")).toBe("1");
    expect(recipeShareValue("0")).toBe("1");
    expect(recipeShareValue("abc")).toBe("1");
  });
});

describe("variantShortNameFallback (the box's placeholder)", () => {
  it("is the variant's first letter in capitals", () => {
    expect(variantShortNameFallback("Half")).toBe("H");
    expect(variantShortNameFallback(" quarter")).toBe("Q");
    expect(variantShortNameFallback("")).toBe("");
  });

  it("is empty when the name doesn't start with a letter (the bill keeps the whole name)", () => {
    expect(variantShortNameFallback("250ml")).toBe("");
    expect(variantShortNameFallback("(Big)")).toBe("");
  });
});

describe("Admin → Menu page variant form", () => {
  const page = readFileSync(resolve(__dirname, "../../src/app/admin/menu/page.tsx"), "utf8");

  it("has a labelled, optional Short name box sent on both add and edit", () => {
    expect(page).toContain('<label htmlFor="vshort">Short name (optional)</label>');
    expect(page).toContain("maxLength={VARIANT_SHORT_NAME_MAX}");
    expect(page).toContain("placeholder={variantShortNameFallback(variantName)}");
    expect(page).toContain("Printed on the bill, e.g. CHICKEN BIRIYANI (Q). Empty = first");
    expect(page.match(/variantSaveBody\(draft/g)).toHaveLength(2);
    expect(page).toContain('setVariantShortName(v.short_name ?? "")');
  });
});
