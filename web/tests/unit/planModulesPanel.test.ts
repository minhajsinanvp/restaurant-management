import { createElement, useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { PlanModulesPanel } from "@/components/admin/PlanModulesPanel";
import { normalizePreview, type ModulePreview } from "@/lib/admin/planModules";
import type { ModuleCatalogState } from "@/lib/admin/useModuleCatalog";

import { CAT } from "./moduleCatalogFixture";
import { click, flush, key, mount, type Mounted } from "./renderHelpers";

// jsdom has no layout: make every element "visible" for the focus-trap's rect check.
Object.defineProperty(HTMLElement.prototype, "getClientRects", {
  configurable: true,
  value() {
    return [{ width: 1, height: 1 }];
  },
});

let mounted: Mounted | null = null;
afterEach(() => {
  mounted?.unmount();
  mounted = null;
  document.body.innerHTML = "";
});

const ready: ModuleCatalogState = { catalog: CAT, loading: false, error: null, reload: () => {} };

type HarnessProps = {
  initial: string[];
  seen: { value: string[] | null };
  loadPreview?: (features: string[]) => Promise<ModulePreview>;
  catalogState?: ModuleCatalogState;
};

function Harness({ initial, seen, loadPreview, catalogState = ready }: HarnessProps) {
  const [enabled, setEnabled] = useState(() => new Set(initial));
  return createElement(PlanModulesPanel, {
    catalogState,
    enabled,
    onChange: (next: Set<string>) => {
      seen.value = [...next].sort();
      setEnabled(next);
    },
    loadPreview,
    idPrefix: "t",
  });
}

function render(props: HarnessProps) {
  mounted = mount(Harness, props);
  return mounted.container;
}

const sw = (k: string) => document.getElementById(`t-${k.replace(/\./g, "-")}`) as HTMLButtonElement;
const dialog = () => document.querySelector('[role="alertdialog"]');
const buttonNamed = (name: string) =>
  [...document.querySelectorAll("button")].find((b) => b.textContent?.trim() === name);

describe("PlanModulesPanel", () => {
  it("shows area cards, core badges, needs hints and the preset summary", () => {
    const root = render({ initial: CAT.presets.restaurant, seen: { value: null } });
    expect([...root.querySelectorAll(".plan-area-title")].map((h) => h.textContent)).toEqual([
      "Core: basic shop",
      "Restaurant",
      "Stock",
      "Team",
      "Business",
    ]);
    expect(root.querySelectorAll(".plan-area-row .plan-module-core")).toHaveLength(7);
    expect(root.textContent).toContain("needs Stock + Branches");
    expect(root.textContent).toContain("11 of 23 on");
    expect(buttonNamed("Restaurant")?.getAttribute("aria-pressed")).toBe("true");
    expect(buttonNamed("Basic (new shop default)")).toBeTruthy();
    expect(sw("tables.floor").getAttribute("role")).toBe("switch");
    expect(sw("tables.floor").getAttribute("aria-checked")).toBe("true");
    expect(sw("inventory.stock").getAttribute("aria-checked")).toBe("false");
    expect(sw("inventory.stock").closest("li")?.classList.contains("is-off")).toBe(true);
  });

  it("a core switch opens the red popup first; Cancel changes nothing", () => {
    const seen = { value: null as string[] | null };
    render({ initial: CAT.presets.restaurant, seen });
    click(sw("catalog.menu"));
    const box = dialog();
    expect(box?.textContent).toContain("Turn off Menu?");
    expect(box?.querySelector(".plan-impact-banner")?.textContent).toMatch(
      /^Not recommended\. Menu, POS billing, Bills and refunds and Reports are part of the basic shop\./,
    );
    const chips = [...(box?.querySelectorAll(".plan-impact-chip.is-off") ?? [])].map((c) => c.textContent);
    expect(chips).toContain("POS billing");
    expect(chips).not.toContain("Menu");
    expect(box?.textContent).toContain("Disappears for this shop");
    expect(box?.textContent).toContain("Nothing is deleted.");
    // Danger confirm: focus starts on Cancel.
    expect(document.activeElement?.textContent).toBe("Cancel");
    key(document.activeElement as Element, "Escape");
    expect(dialog()).toBeNull();
    expect(seen.value).toBeNull();
    expect(sw("catalog.menu").getAttribute("aria-checked")).toBe("true");
  });

  it("confirming applies the cascade", () => {
    const seen = { value: null as string[] | null };
    render({ initial: CAT.presets.restaurant, seen });
    click(sw("catalog.menu"));
    click(buttonNamed("Turn off anyway")!);
    expect(dialog()).toBeNull();
    expect(seen.value).toEqual(["core.staff", "settings.shop_profile", "settings.tax"]);
    expect(sw("billing.pos").getAttribute("aria-checked")).toBe("false");
  });

  it("turning on lists what it needs in green", () => {
    const seen = { value: null as string[] | null };
    render({ initial: [], seen });
    click(sw("inventory.transfers"));
    const box = dialog();
    expect(box?.textContent).toContain("Turn on Transfers?");
    expect(box?.textContent).toContain("Also turns on (needed)");
    expect([...(box?.querySelectorAll(".plan-impact-chip.is-on") ?? [])].map((c) => c.textContent)).toEqual([
      "Menu",
      "Stock",
      "Branches",
    ]);
    expect(box?.querySelector(".plan-impact-banner")).toBeNull();
    click(buttonNamed("Turn on")!);
    expect(seen.value).toEqual(["catalog.menu", "inventory.stock", "inventory.transfers", "tenant.branches"]);
  });

  it("existing shop: shows the server's blockers, notes and kept counts for this click", async () => {
    const loadPreview = vi.fn(async () =>
      normalizePreview({
        turn_off: ["tables.floor"],
        blockers: [{ key: "tables.floor", code: "open_table_tickets", message: "Close 2 open table tickets first." }],
        notes: [],
        counts: [{ key: "tables.floor", label: "tables", count: 14 }],
      }),
    );
    render({ initial: CAT.presets.restaurant, seen: { value: null }, loadPreview });
    click(sw("tables.floor"));
    expect(dialog()?.textContent).toContain("Checking this shop…");
    await flush();
    expect(loadPreview).toHaveBeenCalledTimes(1);
    expect((loadPreview.mock.calls[0] as unknown as [string[]])[0]).not.toContain("tables.floor");
    const box = dialog();
    expect(box?.textContent).toContain("Stop first (save is blocked until done)");
    expect(box?.textContent).toContain("Close 2 open table tickets first.");
    expect(box?.textContent).toContain("14 tables are kept, only hidden.");
    expect(buttonNamed("Turn off")).toBeTruthy();
  });

  it("existing shop: a preview error still lets the switch move", async () => {
    const seen = { value: null as string[] | null };
    const loadPreview = vi.fn(async () => {
      throw new Error("down");
    });
    render({ initial: CAT.presets.restaurant, seen, loadPreview });
    click(sw("orders.kds"));
    await flush();
    expect(dialog()?.textContent).toContain("Could not check this shop");
    click(buttonNamed("Turn off")!);
    expect(seen.value).not.toContain("orders.kds");
  });

  it("presets apply at once on a new shop and confirm on an existing one", async () => {
    const seen = { value: null as string[] | null };
    render({ initial: CAT.presets.basic, seen });
    click(buttonNamed("Everything")!);
    expect(dialog()).toBeNull();
    expect(seen.value).toHaveLength(23);
    mounted?.unmount();

    const seen2 = { value: null as string[] | null };
    const loadPreview = vi.fn(async () => normalizePreview({}));
    render({ initial: CAT.presets.everything, seen: seen2, loadPreview });
    click(buttonNamed("Counter shop")!);
    await flush();
    const box = dialog();
    expect(box?.textContent).toContain("Use the Counter shop preset?");
    expect(box?.textContent).toContain("Turns off");
    click(buttonNamed("Use Counter shop")!);
    expect(seen2.value).toEqual([...CAT.presets.counter].sort());
  });

  it("loading and error states", () => {
    const reload = vi.fn();
    const root = render({
      initial: [],
      seen: { value: null },
      catalogState: { catalog: null, loading: false, error: "Could not load (Ref: abc)", reload },
    });
    expect(root.textContent).toContain("Could not load (Ref: abc)");
    click(buttonNamed("Try again")!);
    expect(reload).toHaveBeenCalled();
    mounted?.unmount();
    const loading = render({
      initial: [],
      seen: { value: null },
      catalogState: { catalog: null, loading: true, error: null, reload },
    });
    expect(loading.textContent).toContain("Loading modules…");
  });
});
