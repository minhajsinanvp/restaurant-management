// Admin → Menu → item save (service-speed.md § 2): cooking time / minutes are Superadmin only since
// 2026-10-29, so the shop's item save never sends them (the server refuses a change with 403
// managed_by_support).
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

import { menuItemSaveBody } from "@/lib/admin/menuItemBody";

const DRAFT = {
  categoryId: "cat-1",
  name: "  Chicken biriyani ",
  basePrice: "180.00",
  taxOn: true,
  taxProfileId: "",
  packing: "5",
  shortCode: " cb ",
};

describe("menuItemSaveBody", () => {
  it("has the item fields and no cooking_time / cook_minutes", () => {
    const body = menuItemSaveBody(DRAFT);
    expect(body).toEqual({
      category_id: "cat-1",
      name: "Chicken biriyani",
      base_price: "180.00",
      tax_profile_id: null,
      packing_charge: "5.00",
      short_code: "CB",
    });
    expect(body).not.toHaveProperty("cooking_time");
    expect(body).not.toHaveProperty("cook_minutes");
  });

  it("Sizes sends the size list and no base price", () => {
    const body = menuItemSaveBody({
      ...DRAFT,
      priceMode: "sizes",
      sizes: [
        { key: "v1", id: "v1", name: "Half", price: " 100 " },
        { key: "new-1", name: " Full ", price: "180" },
      ],
    });
    expect(body).not.toHaveProperty("base_price");
    expect(body.variants).toEqual([
      { id: "v1", price: "100" },
      { name: "Full", price: "180" },
    ]);
  });

  it("One price on an item that had sizes removes them; otherwise sends no size list", () => {
    expect(menuItemSaveBody({ ...DRAFT, priceMode: "one", hadSizes: true }).variants).toEqual([]);
    expect(menuItemSaveBody({ ...DRAFT, priceMode: "one" })).not.toHaveProperty("variants");
  });

  it("leaves the tax profile out when the shop charges no tax", () => {
    const body = menuItemSaveBody({ ...DRAFT, taxOn: false, packing: "" });
    expect(body).not.toHaveProperty("tax_profile_id");
    expect(body.packing_charge).toBe("0.00");
  });
});

describe("Admin → Menu page", () => {
  const page = readFileSync(resolve(__dirname, "../../src/app/admin/menu/page.tsx"), "utf8");

  it("saves items through menuItemSaveBody and has no cook times controls", () => {
    expect(page).toContain("menuItemSaveBody(");
    expect(page).not.toMatch(/cooking_time|cook_minutes/);
    expect(page).not.toContain("CookTimesSheet");
    expect(page).not.toContain("Cook times sheet");
    expect(page).not.toContain("Normal minutes");
  });
});
