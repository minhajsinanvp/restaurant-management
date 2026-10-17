// Kitchen notes (docs/v2/types/kitchen-notes.md): POS pure rules, admin form rules, the
// offline cache and the outbox scope of a note edit.
import { beforeEach, describe, expect, it } from "vitest";

import {
  activeKitchenNoteCount,
  formFromKitchenNote,
  kitchenNoteCreateBody,
  kitchenNoteFormProblem,
  kitchenNotePatch,
  kitchenNoteScopeLabel,
  nextKitchenNoteSortOrder,
  orderKitchenNotes,
  toggleCategoryId,
} from "@/lib/admin/kitchenNotes";
import type { Category } from "@/lib/admin/types";
import {
  buildKitchenNote,
  KITCHEN_NOTE_MAX,
  kitchenNoteCounter,
  kitchenNoteLength,
  kitchenNoteProblem,
  lineKitchenNote,
  normaliseKitchenNote,
  parseKitchenNote,
  presetsForItem,
  togglePreset,
  withLineKitchenNote,
} from "@/lib/pos/kitchenNotes";
import { loadCache, saveCache } from "@/lib/pos/offline/cache";
import { offlineDb } from "@/lib/pos/offline/db";
import { jobScope } from "@/lib/pos/offline/scopes";
import type { KitchenNote, Order } from "@/lib/pos/types";

const BEV = "c-bev";
const DES = "c-des";
const MAINS = "c-mains";

const note = (over: Partial<KitchenNote>): KitchenNote => ({
  id: over.text ?? "n",
  text: "Less spicy",
  category_ids: [],
  sort_order: 0,
  is_active: true,
  ...over,
});

const PRESETS: KitchenNote[] = [
  note({ id: "n-parcel", text: "Parcel", sort_order: 4 }),
  note({ id: "n-less", text: "Less spicy", sort_order: 0 }),
  note({ id: "n-ice", text: "No ice", category_ids: [BEV, DES], sort_order: 5 }),
  note({ id: "n-onion", text: "No onion", sort_order: 2 }),
  note({ id: "n-coconut", text: "No coconut", sort_order: 2 }),
  note({ id: "n-old", text: "Old preset", is_active: false }),
];

describe("presetsForItem", () => {
  it("offers active every-item presets plus the item's category ones, sort_order then text", () => {
    const tea = presetsForItem(PRESETS, { category: BEV }).map((n) => n.text);
    expect(tea).toEqual(["Less spicy", "No coconut", "No onion", "Parcel", "No ice"]);
    const dosa = presetsForItem(PRESETS, { category: MAINS }).map((n) => n.text);
    expect(dosa).toEqual(["Less spicy", "No coconut", "No onion", "Parcel"]);
  });

  it("an item without category info (old cached menu) only gets every-item presets", () => {
    expect(presetsForItem(PRESETS, {}).map((n) => n.text)).not.toContain("No ice");
    expect(presetsForItem(PRESETS, null)).toHaveLength(4);
  });

  it("tolerates no presets / older API and drops blank or duplicate texts", () => {
    expect(presetsForItem(null, { category: BEV })).toEqual([]);
    expect(presetsForItem(undefined, { category: BEV })).toEqual([]);
    const messy = [note({ id: "a", text: "  Less   spicy " }), note({ id: "b", text: "less spicy" }), note({ id: "c", text: "  " })];
    expect(presetsForItem(messy, { category: BEV })).toEqual([note({ id: "a", text: "Less spicy" })]);
  });
});

describe("building the note", () => {
  it("keeps chips in tap order and toggles them off", () => {
    let picked = togglePreset([], "No onion");
    picked = togglePreset(picked, "Less spicy");
    expect(picked).toEqual(["No onion", "Less spicy"]);
    expect(togglePreset(picked, "No onion")).toEqual(["Less spicy"]);
  });

  it("joins presets with commas, then ' · ' and the free text, normalised", () => {
    expect(buildKitchenNote(["Less spicy", "No onion"], "for kid")).toBe("Less spicy, No onion · for kid");
    expect(buildKitchenNote(["Less spicy"], "")).toBe("Less spicy");
    expect(buildKitchenNote([], "  for   the  kid ")).toBe("for the kid");
    expect(buildKitchenNote([], "   ")).toBe("");
    expect(normaliseKitchenNote(" a \t b\n c ")).toBe("a b c");
  });

  it("counts code points like the server and refuses more than 80", () => {
    expect(kitchenNoteLength("🌶️x")).toBe(3); // pepper + variation selector + x
    expect(kitchenNoteCounter("Less spicy")).toBe(`10/${KITCHEN_NOTE_MAX}`);
    expect(kitchenNoteProblem("a".repeat(80))).toBeNull();
    expect(kitchenNoteProblem("a".repeat(81))).toBe("Kitchen note is too long (81/80)");
  });
});

describe("parseKitchenNote", () => {
  const offered = ["Less spicy", "No onion", "Parcel", "No onion, no garlic"];

  it("round-trips what the POS builds", () => {
    const built = buildKitchenNote(["No onion", "Less spicy"], "for kid");
    expect(parseKitchenNote(built, offered)).toEqual({ picked: ["No onion", "Less spicy"], text: "for kid" });
    expect(parseKitchenNote("Parcel", offered)).toEqual({ picked: ["Parcel"], text: "" });
  });

  it("only leading exact matches become chips; the rest stays free text", () => {
    expect(parseKitchenNote("Less spicy, extra salt · kid", offered)).toEqual({
      picked: ["Less spicy"],
      text: "extra salt · kid",
    });
    expect(parseKitchenNote("extra salt, Less spicy", offered)).toEqual({ picked: [], text: "extra salt, Less spicy" });
    // Case differs → not the preset.
    expect(parseKitchenNote("less spicy", offered)).toEqual({ picked: [], text: "less spicy" });
    // A preset that is only a prefix of a word is not a match.
    expect(parseKitchenNote("Parcels please", offered)).toEqual({ picked: [], text: "Parcels please" });
    // A repeated preset ends the chips.
    expect(parseKitchenNote("Parcel, Parcel", offered)).toEqual({ picked: ["Parcel"], text: "Parcel" });
  });

  it("matches presets that contain a comma, longest first", () => {
    expect(parseKitchenNote("No onion, no garlic · mild", offered)).toEqual({
      picked: ["No onion, no garlic"],
      text: "mild",
    });
    expect(parseKitchenNote("No onion, Parcel", offered)).toEqual({ picked: ["No onion", "Parcel"], text: "" });
  });

  it("handles empty / legacy notes and presets no longer offered", () => {
    expect(parseKitchenNote("", offered)).toEqual({ picked: [], text: "" });
    expect(parseKitchenNote(null, offered)).toEqual({ picked: [], text: "" });
    expect(parseKitchenNote("No ice", offered)).toEqual({ picked: [], text: "No ice" });
    expect(parseKitchenNote("  Less   spicy ", offered)).toEqual({ picked: ["Less spicy"], text: "" });
  });
});

describe("line helpers", () => {
  it("reads the line note and patches one line locally", () => {
    expect(lineKitchenNote({})).toBe("");
    expect(lineKitchenNote({ kitchen_note: " No onion " })).toBe("No onion");
    const order: Order = {
      id: "o1",
      number: "ORD-1",
      status: "open",
      table: null,
      table_label: "Takeaway",
      invoice: null,
      lines: [
        { id: "l1", name_snapshot: "Dosa", quantity: "1", unit_price: "100.00", status: "pending" },
        { id: "l2", name_snapshot: "Tea", quantity: "1", unit_price: "20.00", status: "pending", kitchen_note: "No ice" },
      ],
    };
    const next = withLineKitchenNote(order, "l1", "Less spicy");
    expect(next.lines.map((l) => l.kitchen_note)).toEqual(["Less spicy", "No ice"]);
    expect(order.lines[0].kitchen_note).toBeUndefined(); // not mutated
  });
});

describe("admin kitchen-note rules", () => {
  const cats: Category[] = [
    { id: DES, name: "Desserts", slug: "desserts", sort_order: 3, is_active: true },
    { id: BEV, name: "Beverages", slug: "beverages", sort_order: 1, is_active: true },
  ];

  it("labels the scope: all items, category names in menu order, removed categories", () => {
    expect(kitchenNoteScopeLabel({ category_ids: [] }, cats)).toBe("All items");
    expect(kitchenNoteScopeLabel({ category_ids: [DES, BEV] }, cats)).toBe("Beverages, Desserts");
    expect(kitchenNoteScopeLabel({ category_ids: [BEV, "gone"] }, cats)).toBe("Beverages, 1 removed category");
  });

  it("validates text, duplicates, sort order and the 40-active limit", () => {
    const others = [note({ id: "a", text: "Less spicy" }), note({ id: "b", text: "Old", is_active: false })];
    const ctx = { others, activeCount: 1, editing: null };
    const form = (over: Partial<ReturnType<typeof formFromKitchenNote>> = {}) => ({
      text: "No onion",
      categoryIds: [],
      sortOrder: "0",
      ...over,
    });
    expect(kitchenNoteFormProblem(form(), ctx)).toBeNull();
    expect(kitchenNoteFormProblem(form({ text: "  " }), ctx)).toBe("Enter the note text");
    expect(kitchenNoteFormProblem(form({ text: "x".repeat(31) }), ctx)).toBe("Note text is too long (max 30)");
    expect(kitchenNoteFormProblem(form({ text: " less  SPICY " }), ctx)).toBe("“Less spicy” already exists");
    // Re-adding a removed text is fine for a new note (the server reactivates it)…
    expect(kitchenNoteFormProblem(form({ text: "old" }), ctx)).toBeNull();
    // …but renaming another note onto it is not.
    expect(kitchenNoteFormProblem(form({ text: "old" }), { ...ctx, editing: note({ id: "c" }) })).toMatch(/restore it/);
    expect(kitchenNoteFormProblem(form({ sortOrder: "-1" }), ctx)).toMatch(/whole number/);
    expect(kitchenNoteFormProblem(form({ sortOrder: "1.5" }), ctx)).toMatch(/whole number/);
    expect(kitchenNoteFormProblem(form({ sortOrder: "1000000" }), ctx)).toBeNull();
    expect(kitchenNoteFormProblem(form({ sortOrder: "1000001" }), ctx)).toBe(
      "Sort order must be a whole number from 0 to 1000000",
    );
    expect(kitchenNoteFormProblem(form(), { ...ctx, activeCount: 40 })).toMatch(/At most 40/);
    expect(kitchenNoteFormProblem(form(), { ...ctx, activeCount: 40, editing: note({ id: "c" }) })).toBeNull();
  });

  it("builds create bodies and minimal patches", () => {
    const existing = note({ id: "x", text: "No ice", category_ids: [BEV, DES], sort_order: 5 });
    const form = formFromKitchenNote(existing, 9);
    expect(form).toEqual({ text: "No ice", categoryIds: [BEV, DES], sortOrder: "5" });
    expect(kitchenNotePatch(existing, form)).toEqual({});
    // Same categories in another order is not a change.
    expect(kitchenNotePatch(existing, { ...form, categoryIds: [DES, BEV] })).toEqual({});
    expect(kitchenNotePatch(existing, { text: " No  ice cubes ", categoryIds: [], sortOrder: "2" })).toEqual({
      text: "No ice cubes",
      category_ids: [],
      sort_order: 2,
    });
    expect(formFromKitchenNote(null, 7)).toEqual({ text: "", categoryIds: [], sortOrder: "7" });
    expect(kitchenNoteCreateBody({ text: " Parcel ", categoryIds: [BEV], sortOrder: " 3 " })).toEqual({
      text: "Parcel",
      category_ids: [BEV],
      sort_order: 3,
    });
  });

  it("orders, counts, numbers and toggles", () => {
    const list = [
      note({ id: "1", text: "B", sort_order: 1 }),
      note({ id: "2", text: "Z", sort_order: 0, is_active: false }),
      note({ id: "3", text: "A", sort_order: 1 }),
    ];
    expect(orderKitchenNotes(list).map((n) => n.text)).toEqual(["A", "B", "Z"]);
    expect(activeKitchenNoteCount(list)).toBe(2);
    expect(activeKitchenNoteCount(null)).toBe(0);
    expect(nextKitchenNoteSortOrder(list)).toBe(2);
    // Removed presets don't push new ones down (same default as the server).
    expect(nextKitchenNoteSortOrder([...list, note({ id: "4", text: "Q", sort_order: 50, is_active: false })])).toBe(2);
    expect(nextKitchenNoteSortOrder([])).toBe(0);
    expect(toggleCategoryId([BEV], DES)).toEqual([BEV, DES]);
    expect(toggleCategoryId([BEV, DES], BEV)).toEqual([DES]);
  });
});

describe("offline", () => {
  beforeEach(async () => {
    await offlineDb.cache.clear();
  });

  it("caches presets with the menu; a save without them (floor) keeps the cached ones", async () => {
    expect(await loadCache()).toBeNull();
    await saveCache([], []);
    expect((await loadCache())?.kitchen_notes).toBeNull(); // never fetched → no notes UI
    await saveCache([], [], [PRESETS[0]]);
    expect((await loadCache())?.kitchen_notes).toEqual([PRESETS[0]]);
    await saveCache([], []);
    expect((await loadCache())?.kitchen_notes).toEqual([PRESETS[0]]);
    await saveCache([], [], []);
    expect((await loadCache())?.kitchen_notes).toEqual([]);
  });

  it("a note edit replays in order with its ticket (scoped to the order, not a barrier)", () => {
    const O1 = "11111111-1111-4111-8111-111111111111";
    const L1 = "33333333-3333-4333-8333-333333333333";
    const scope = jobScope({
      path: `/orders/lines/${L1}/note/`,
      kind: "order.line_note",
      client_uuid: "u1",
      table_id: null,
      scope: [O1],
      body: { kitchen_note: "No onion" },
    });
    expect(scope.keys.sort()).toEqual([O1, L1].sort());
    expect(scope.lineOnly).toBe(false);
  });
});
