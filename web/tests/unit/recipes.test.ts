// Recipe per dish (docs/v2/types/inventory.md § Recipe per dish): cost maths, grouping, form
// checks and the Admin → Stock → Recipes panel (components/admin/RecipesPanel.tsx).
import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi, type Mock } from "vitest";

vi.mock("@/lib/admin/api", async (orig) => ({ ...(await orig<typeof import("@/lib/admin/api")>()), api: vi.fn() }));

import { RecipesPanel } from "@/components/admin/RecipesPanel";
import { api, ApiError } from "@/lib/admin/api";
import {
  costPercent,
  groupRecipes,
  lineCost,
  nextFreeStock,
  recipeBody,
  recipeCost,
  recipeDishCount,
  recipePrice,
  recipeRowsError,
  rowsCost,
  rowsForDish,
  stockOptions,
  trimQty,
  validQty,
} from "@/lib/admin/recipes";
import type { MenuItem, RecipeComponent, StockItem } from "@/lib/admin/types";

import { click, flush, mount, type Mounted } from "./renderHelpers";

function menuItem(over: Partial<MenuItem> = {}): MenuItem {
  return {
    id: "m-biri",
    category: "c1",
    category_name: "Rice",
    name: "Chicken Biriyani",
    base_price: "180.00",
    currency_code: "INR",
    is_veg: false,
    is_active: true,
    variants: [],
    ...over,
  };
}

function stockItem(id: string, name: string, unit: string, cost: string | null, over: Partial<StockItem> = {}): StockItem {
  return {
    id,
    name,
    sku: id,
    unit,
    qty_on_hand: "10.000",
    reorder_level: "0.000",
    cost_per_unit: cost,
    currency_code: "INR",
    is_active: true,
    is_low_stock: false,
    ...over,
  };
}

function comp(menu: MenuItem, s: StockItem, qty: string, over: Partial<RecipeComponent> = {}): RecipeComponent {
  return {
    id: `${menu.id}-${s.id}`,
    menu_item: menu.id,
    menu_item_name: menu.name,
    stock_item: s.id,
    stock_item_name: s.name,
    stock_item_sku: s.sku,
    stock_item_unit: s.unit,
    stock_item_cost_per_unit: s.cost_per_unit,
    stock_item_is_active: s.is_active,
    qty_per_sale: qty,
    ...over,
  };
}

const BIRI = menuItem();
const GHEE = menuItem({ id: "m-ghee", name: "Ghee Rice", base_price: "90.00" });
const RICE = stockItem("s-rice", "Rice", "kg", "90.00");
const CHICKEN = stockItem("s-chicken", "Chicken", "kg", "220.00");
const OIL = stockItem("s-oil", "Oil", "L", null);
const STOCK = [RICE, CHICKEN, OIL];

describe("recipe cost maths", () => {
  it("prices a row to 2 decimals, half up, and skips rows without a unit cost", () => {
    expect(lineCost("0.200", "90.00")).toBe("18.00");
    expect(lineCost("0.150", "220")).toBe("33.00");
    expect(lineCost("0.333", "10.005")).toBe("3.33"); // 3.331665
    expect(lineCost("0.005", "1.00")).toBe("0.01"); // 0.005 rounds up
    expect(lineCost("0.004", "1.00")).toBe("0.00");
    expect(lineCost("0.2", null)).toBeNull();
    expect(lineCost("0.2", "")).toBeNull();
  });

  it("adds the rounded rows and counts the uncosted ones", () => {
    expect(
      recipeCost([
        { qty: "0.200", costPerUnit: "90" },
        { qty: "0.150", costPerUnit: "220" },
        { qty: "0.030", costPerUnit: null },
      ]),
    ).toEqual({ cost: "51.00", missingCost: 1 });
  });

  it("gives a whole % of the price, or null when it can't", () => {
    expect(costPercent("62.40", "180.00", true)).toBe(35); // 34.67
    expect(costPercent("0.00", "180.00", false)).toBeNull();
    expect(costPercent("10.00", "0.00", true)).toBeNull();
    expect(costPercent("10.00", null, true)).toBeNull();
  });

  it("takes the full-recipe size's price when the dish has sizes", () => {
    const sized = menuItem({
      base_price: "120.00",
      variants: [
        { id: "v-h", name: "Half", price: "120.00", recipe_share: "0.500", sort_order: 0 },
        { id: "v-f", name: "Full", price: "220.00", recipe_share: "1.000", sort_order: 1 },
      ],
    });
    expect(recipePrice(sized)).toEqual({ amount: "220.00", size: "Full", currency: "INR" });
    expect(recipePrice(BIRI)).toEqual({ amount: "180.00", size: null, currency: "INR" });
    const onlyHalf = menuItem({ variants: [{ id: "v-h", name: "Half", price: "100.00", recipe_share: "0.5" }] });
    expect(recipePrice(onlyHalf).amount).toBe("180.00");
  });
});

describe("groupRecipes", () => {
  it("makes one row per dish with its ingredients by name", () => {
    const dishes = groupRecipes(
      [comp(BIRI, RICE, "0.200"), comp(GHEE, RICE, "0.150"), comp(BIRI, CHICKEN, "0.150"), comp(BIRI, OIL, "0.030")],
      [BIRI, GHEE],
    );
    expect(dishes.map((d) => d.name)).toEqual(["Chicken Biriyani", "Ghee Rice"]);
    const [biri, ghee] = dishes;
    expect(biri.lines.map((l) => l.name)).toEqual(["Chicken", "Oil", "Rice"]);
    expect([biri.cost, biri.missingCost, biri.pct]).toEqual(["51.00", 1, 28]);
    expect([ghee.cost, ghee.missingCost, ghee.pct]).toEqual(["13.50", 0, 15]);
    expect(recipeDishCount([comp(BIRI, RICE, "0.2"), comp(BIRI, OIL, "0.03"), comp(GHEE, RICE, "0.1")])).toBe(2);
  });

  it("gives no % when no ingredient has a cost", () => {
    const [d] = groupRecipes([comp(BIRI, OIL, "0.030")], [BIRI]);
    expect([d.cost, d.missingCost, d.pct]).toEqual(["0.00", 1, null]);
  });
});

describe("the recipe form rows", () => {
  const removedOil = { ...OIL, is_active: false };
  const dish = groupRecipes([comp(BIRI, RICE, "0.200"), comp(BIRI, removedOil, "0.030")], [BIRI])[0];

  it("lists active stock plus removed items already in the dish", () => {
    expect(stockOptions([RICE, CHICKEN], dish).map((o) => [o.name, o.isActive])).toEqual([
      ["Chicken", true],
      ["Oil", false],
      ["Rice", true],
    ]);
    expect(stockOptions([RICE, CHICKEN, removedOil], null).map((o) => o.name)).toEqual(["Chicken", "Rice"]);
  });

  it("opens a dish's rows with the typed quantities", () => {
    expect(rowsForDish(dish).map((r) => [r.stockItemId, r.qty])).toEqual([
      ["s-oil", "0.03"],
      ["s-rice", "0.2"],
    ]);
    expect(rowsForDish(null)).toHaveLength(1);
    expect([trimQty("1.000"), trimQty("0.250"), trimQty("2")]).toEqual(["1", "0.25", "2"]);
  });

  it("picks the next unused active stock item for a new row", () => {
    const opts = stockOptions(STOCK, null);
    expect(nextFreeStock([{ key: "a", stockItemId: "s-chicken", qty: "" }], opts)).toBe("s-oil");
    expect(nextFreeStock(opts.map((o) => ({ key: o.id, stockItemId: o.id, qty: "1" })), opts)).toBe("");
  });

  it("accepts 0.001 to 99 999 with up to 3 decimals", () => {
    for (const ok of ["0.001", "0.25", ".5", "1", "99999"]) expect(validQty(ok)).toBe(true);
    for (const bad of ["", "0", "0.0004", "0.0001", "-1", "abc", "1.2345", "100000", "1e3"]) expect(validQty(bad)).toBe(false);
  });

  it("says what is wrong in plain words", () => {
    const opts = stockOptions(STOCK, null);
    const row = (stockItemId: string, qty: string) => ({ key: `${stockItemId}${qty}`, stockItemId, qty });
    expect(recipeRowsError([row("", "")], opts)).toBe("Add at least one ingredient.");
    expect(recipeRowsError([row("", "0.2")], opts)).toBe("Choose an ingredient on every row, or remove the empty row.");
    expect(recipeRowsError([row("s-rice", "0.2"), row("s-rice", "0.1")], opts)).toBe("Rice is in the recipe twice.");
    expect(recipeRowsError([row("s-rice", "0")], opts)).toBe(
      "Enter how much Rice one plate uses (more than 0, up to 3 decimals).",
    );
    expect(recipeRowsError([row("s-rice", "0.2"), row("", "")], opts)).toBeNull();
    expect(recipeBody([row("s-rice", " 0.2 "), row("", "")])).toEqual({
      components: [{ stock_item_id: "s-rice", qty_per_sale: "0.2" }],
    });
  });

  it("costs the form's rows live, leaving out rows not ready yet", () => {
    const opts = stockOptions(STOCK, null);
    expect(
      rowsCost(
        [
          { key: "a", stockItemId: "s-rice", qty: "0.2" },
          { key: "b", stockItemId: "s-chicken", qty: "0.1" },
          { key: "c", stockItemId: "s-oil", qty: "0.03" },
          { key: "d", stockItemId: "s-chicken", qty: "abc" },
        ],
        opts,
      ),
    ).toEqual({ cost: "40.00", missingCost: 1, costed: 2 });
  });
});

// --- the panel ---------------------------------------------------------------------------

function setValue(el: HTMLInputElement | HTMLSelectElement, value: string) {
  act(() => {
    const proto = el instanceof HTMLSelectElement ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, "value")!.set!.call(el, value);
    el.dispatchEvent(new Event(el instanceof HTMLSelectElement ? "change" : "input", { bubbles: true }));
  });
}

function submit(form: HTMLFormElement) {
  act(() => {
    form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
  });
}

function button(root: ParentNode, label: string): HTMLButtonElement {
  const b = root.querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`);
  if (!b) throw new Error(`no button ${label}`);
  return b;
}

describe("RecipesPanel", () => {
  let view: Mounted | null = null;
  const apiMock = api as unknown as Mock;
  let onChanged: Mock<() => Promise<void>>;
  let confirm: Mock<() => Promise<boolean>>;

  beforeEach(() => {
    apiMock.mockReset();
    onChanged = vi.fn(async () => {});
    confirm = vi.fn(async () => true);
  });
  afterEach(() => {
    view?.unmount();
    view = null;
  });

  function render(components: RecipeComponent[]) {
    view = mount(RecipesPanel, { loaded: true, menu: [BIRI, GHEE], stock: STOCK, components, onChanged, confirm });
    return view.container;
  }

  it("lists one row per dish with its cost, % of price and missing costs", () => {
    const root = render([comp(BIRI, RICE, "0.200"), comp(BIRI, CHICKEN, "0.150"), comp(BIRI, OIL, "0.030")]);
    const rows = root.querySelectorAll("tbody tr");
    expect(rows).toHaveLength(1);
    const text = rows[0].textContent ?? "";
    expect(text).toContain("Chicken Biriyani");
    expect(text).toContain("3 ingredients · Chicken, Oil, Rice");
    expect(text).toContain("₹51.00");
    expect(text).toContain("28% of ₹180.00");
    expect(text).toContain("No cost for 1");
  });

  it("adds a recipe with many ingredients in one save", async () => {
    apiMock.mockResolvedValue([]);
    const root = render([comp(GHEE, RICE, "0.150")]);
    click(button(root, "Add recipe"));
    const drawer = document.querySelector<HTMLElement>(".admin-drawer-panel")!;
    expect(drawer.textContent).toContain("Add recipe");
    // A dish without a recipe is picked first; the first row starts on the first stock item.
    expect(drawer.querySelector<HTMLSelectElement>("#recipe-dish")!.value).toBe("m-biri");
    setValue(drawer.querySelector<HTMLInputElement>('input[aria-label="Qty per plate, row 1"]')!, "0.15");
    click(button(drawer, "Add ingredient"));
    setValue(drawer.querySelector<HTMLInputElement>('input[aria-label="Qty per plate, row 2"]')!, "0.03");
    click(button(drawer, "Add ingredient"));
    setValue(drawer.querySelector<HTMLInputElement>('input[aria-label="Qty per plate, row 3"]')!, "0.2");
    const ingredients = [...drawer.querySelectorAll<HTMLSelectElement>('select[aria-label^="Ingredient"]')].map((s) => s.value);
    expect(ingredients).toEqual(["s-chicken", "s-oil", "s-rice"]);
    expect(drawer.querySelector(".recipe-total")!.textContent).toContain("Dish cost ₹51.00");
    expect(drawer.querySelector(".recipe-total")!.textContent).toContain("28% of ₹180.00");
    expect(drawer.textContent).toContain("No unit cost for 1 ingredient");

    submit(drawer.querySelector("form")!);
    await flush();
    expect(apiMock).toHaveBeenCalledWith("/inventory/recipes/m-biri/", {
      method: "PUT",
      body: {
        components: [
          { stock_item_id: "s-chicken", qty_per_sale: "0.15" },
          { stock_item_id: "s-oil", qty_per_sale: "0.03" },
          { stock_item_id: "s-rice", qty_per_sale: "0.2" },
        ],
      },
    });
    expect(onChanged).toHaveBeenCalledTimes(1);
    expect(document.querySelector(".admin-drawer-panel")).toBeNull();
    expect(root.textContent).toContain("Recipe saved · Chicken Biriyani");
  });

  it("edits a recipe: opens its rows, removes one and stops a bad quantity", async () => {
    apiMock.mockResolvedValue([]);
    const root = render([comp(BIRI, RICE, "0.200"), comp(BIRI, CHICKEN, "0.150")]);
    click(button(root, "Edit recipe · Chicken Biriyani"));
    const drawer = document.querySelector<HTMLElement>(".admin-drawer-panel")!;
    expect(drawer.textContent).toContain("Edit recipe");
    expect(drawer.querySelector<HTMLSelectElement>("#recipe-dish")!.value).toBe("m-biri");
    click(button(drawer, "Remove Chicken (row 1)"));
    const qty = drawer.querySelector<HTMLInputElement>('input[aria-label="Qty per plate, row 1"]')!;
    expect(qty.value).toBe("0.2");
    setValue(qty, "0");
    submit(drawer.querySelector("form")!);
    await flush();
    expect(apiMock).not.toHaveBeenCalled();
    expect(drawer.querySelector('[role="alert"]')!.textContent).toBe(
      "Enter how much Rice one plate uses (more than 0, up to 3 decimals).",
    );
    setValue(qty, "0.25");
    submit(drawer.querySelector("form")!);
    await flush();
    expect(apiMock).toHaveBeenCalledWith("/inventory/recipes/m-biri/", {
      method: "PUT",
      body: { components: [{ stock_item_id: "s-rice", qty_per_sale: "0.25" }] },
    });
  });

  it("shows the server's message when a save is refused", async () => {
    apiMock.mockRejectedValue(new ApiError(400, "validation_error", "Oil was removed from stock"));
    const root = render([comp(BIRI, RICE, "0.200")]);
    click(button(root, "Edit recipe · Chicken Biriyani"));
    const drawer = document.querySelector<HTMLElement>(".admin-drawer-panel")!;
    submit(drawer.querySelector("form")!);
    await flush();
    expect(drawer.querySelector('[role="alert"]')!.textContent).toBe("Oil was removed from stock");
    expect(onChanged).not.toHaveBeenCalled();
  });

  it("deletes a whole recipe only after the owner says yes", async () => {
    apiMock.mockResolvedValue({ deleted: 2 });
    const root = render([comp(BIRI, RICE, "0.200"), comp(BIRI, CHICKEN, "0.150")]);
    confirm.mockResolvedValueOnce(false);
    click(button(root, "Delete recipe · Chicken Biriyani"));
    await flush();
    expect(apiMock).not.toHaveBeenCalled();

    click(button(root, "Delete recipe · Chicken Biriyani"));
    await flush();
    expect(confirm).toHaveBeenLastCalledWith(
      expect.objectContaining({ title: "Delete the recipe of “Chicken Biriyani”?", danger: true }),
    );
    expect(apiMock).toHaveBeenCalledWith("/inventory/recipes/m-biri/", { method: "DELETE" });
    expect(onChanged).toHaveBeenCalledTimes(1);
    expect(root.textContent).toContain("Recipe deleted · Chicken Biriyani");
  });
});
