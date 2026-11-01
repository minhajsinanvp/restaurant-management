// Admin → Menu → item drawer, Price: One price | Sizes (catalog.md § Sizes on the item form).
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

import {
  ITEM_SIZES_MAX,
  newSizeRow,
  removedSizeNames,
  sizeRowsFrom,
  sizeRowsProblem,
  sizesSaveBody,
  starterSizeRows,
  type SizeRow,
} from "@/lib/admin/itemSizes";

const row = (name: string, price: string, id?: string): SizeRow => ({ key: id ?? `k-${name}`, id, name, price });

const ITEM = {
  variants: [
    { id: "v-half", name: "Half", price: "100.00", currency_code: "INR", is_active: true, sort_order: 0 },
    { id: "v-full", name: "Full", price: "180.00", currency_code: "INR", is_active: true, sort_order: 1 },
  ],
};

describe("size rows", () => {
  it("start with Half and Full, prices empty, each with its own key", () => {
    const rows = starterSizeRows();
    expect(rows.map((r) => [r.name, r.price, r.id])).toEqual([
      ["Half", "", undefined],
      ["Full", "", undefined],
    ]);
    expect(new Set([...rows, newSizeRow()].map((r) => r.key)).size).toBe(3);
  });

  it("come from the item's sizes, keeping their ids", () => {
    expect(sizeRowsFrom(ITEM)).toEqual([
      { key: "v-half", id: "v-half", name: "Half", price: "100.00" },
      { key: "v-full", id: "v-full", name: "Full", price: "180.00" },
    ]);
  });
});

describe("sizeRowsProblem", () => {
  it("is null for good rows", () => {
    expect(sizeRowsProblem([row("Half", "100"), row("Full", "180.50")])).toBeNull();
    expect(sizeRowsProblem([row("Free", "0")])).toBeNull();
  });

  it("names the row and the box to fix", () => {
    expect(sizeRowsProblem([])?.message).toBe("Add at least one size, or pick One price.");
    expect(sizeRowsProblem([row("  ", "10")])).toMatchObject({ message: "Give every size a name.", field: "name" });
    expect(sizeRowsProblem([row("Half", "1"), row(" half ", "2")])).toMatchObject({
      message: "“half” is there twice. Each size needs its own name.",
      key: "k- half ",
      field: "name",
    });
    for (const price of ["", "abc", "1.234", "-5", "."]) {
      expect(sizeRowsProblem([row("Half", price)])).toMatchObject({ field: "price", key: "k-Half" });
    }
    const many = Array.from({ length: ITEM_SIZES_MAX + 1 }, (_, i) => row(`S${i}`, "1"));
    expect(sizeRowsProblem(many)?.message).toBe(`An item can have up to ${ITEM_SIZES_MAX} sizes.`);
  });
});

describe("sizesSaveBody", () => {
  it("sends kept sizes by id and new ones by name, in order", () => {
    expect(sizesSaveBody([row("Half", " 110 ", "v-half"), row(" Quarter ", "60")])).toEqual([
      { id: "v-half", price: "110" },
      { name: "Quarter", price: "60" },
    ]);
  });
});

describe("removedSizeNames", () => {
  it("lists the sizes this save takes away", () => {
    expect(removedSizeNames(null, "sizes", [])).toEqual([]);
    expect(removedSizeNames(ITEM, "sizes", sizeRowsFrom(ITEM))).toEqual([]);
    expect(removedSizeNames(ITEM, "sizes", [row("Full", "180", "v-full"), row("Half", "100")])).toEqual(["Half"]);
    expect(removedSizeNames(ITEM, "one", sizeRowsFrom(ITEM))).toEqual(["Half", "Full"]);
  });
});

describe("Admin → Menu item drawer", () => {
  const page = readFileSync(resolve(__dirname, "../../src/app/admin/menu/page.tsx"), "utf8");

  it("asks One price or Sizes and has no Base price box", () => {
    expect(page).toContain(">\n                One price\n");
    expect(page).toContain(">\n                Sizes\n");
    expect(page).not.toContain("Base price (");
    expect(page).toContain("sizeRowsProblem(itemSizes)");
  });
});
