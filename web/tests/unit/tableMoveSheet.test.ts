import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { TableMoveSheet, type TableMoveOutcome } from "@/components/pos/TableMoveSheet";
import { TABLE_MOVES_OFFLINE_MESSAGE } from "@/lib/pos/tableMoves";
import type { FloorRow, Order, OrderLine } from "@/lib/pos/types";

import { click, key, mount, type Mounted } from "./renderHelpers";

Object.defineProperty(HTMLElement.prototype, "getClientRects", {
  configurable: true,
  value() {
    return [{ width: 1, height: 1 }];
  },
});

function line(id: string, status = "pending", extra: Partial<OrderLine> = {}): OrderLine {
  return { id, name_snapshot: `Dish ${id}`, quantity: "1", unit_price: "100.00", status, invoice: null, ...extra };
}

const ord41: Order = {
  id: "o41",
  number: "ORD-0041",
  status: "in_kitchen",
  table: "t3",
  table_label: "T3",
  invoice: null,
  lines: [line("a", "preparing"), line("b"), line("c", "served", { invoice: "inv1" })],
};

const ord42: Order = {
  id: "o42",
  number: "ORD-0042",
  status: "in_kitchen",
  table: "t4",
  table_label: "T4",
  invoice: null,
  lines: [line("x", "preparing")],
};

const floor: FloorRow[] = [
  {
    table: { id: "t3", code: "T3", name: "T3", display_name: "T3", capacity: 4, status: "occupied" },
    current_order_id: "o41",
    current_order_number: "ORD-0041",
  },
  {
    table: { id: "t4", code: "T4", name: "T4", display_name: "T4", capacity: 4, status: "occupied" },
    current_order_id: "o42",
    current_order_number: "ORD-0042",
  },
  {
    table: { id: "t5", code: "T5", name: "T5", display_name: "T5", capacity: 2, status: "free" },
    current_order_id: null,
    current_order_number: null,
  },
];

type Call = { url: string; method: string; body: unknown; headers: Record<string, string> };

function reply(payload: unknown, status = 200) {
  return { ok: status < 400, status, statusText: "", json: async () => payload };
}

let calls: Call[] = [];
let mutate: (call: Call) => ReturnType<typeof reply>;

beforeEach(() => {
  calls = [];
  mutate = () => reply({ ok: true, data: { ...ord41, table: "t5", table_label: "T5" } });
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit) => {
      const call: Call = {
        url,
        method: init.method || "GET",
        body: init.body ? JSON.parse(String(init.body)) : undefined,
        headers: init.headers as Record<string, string>,
      };
      calls.push(call);
      if (url.endsWith("/tables/floor/")) return reply({ ok: true, data: floor });
      if (url.includes("/orders/?active=1")) return reply({ ok: true, data: [ord41, ord42] });
      return mutate(call);
    }),
  );
});

let mounted: Mounted | null = null;
afterEach(() => {
  mounted?.unmount();
  mounted = null;
  document.body.innerHTML = "";
});

async function settle() {
  await act(async () => {
    await new Promise((r) => setTimeout(r, 0));
  });
}

function visible(el: Element): boolean {
  return !el.closest("[hidden]");
}

function button(text: string): HTMLButtonElement {
  const found = Array.from(document.querySelectorAll("button")).find(
    (b) => visible(b) && (b.textContent || "").trim() === text,
  );
  if (!found) throw new Error(`No visible button "${text}"`);
  return found;
}

function tableButton(code: string): HTMLButtonElement {
  const el = Array.from(document.querySelectorAll(".tm-table")).find(
    (b) => visible(b) && b.querySelector(".tm-table__code")?.textContent === code,
  );
  if (!el) throw new Error(`No table ${code}`);
  return el as HTMLButtonElement;
}

function render(props: Partial<Parameters<typeof TableMoveSheet>[0]> = {}) {
  const onDone = vi.fn<(o: TableMoveOutcome) => void>();
  const onClose = vi.fn();
  mounted = mount(TableMoveSheet, {
    order: ord41,
    initialLineIds: [],
    money: (v: string | number | null | undefined) => `INR ${v}`,
    onClose,
    onDone,
    ...props,
  });
  return { onDone, onClose };
}

describe("TableMoveSheet", () => {
  it("shift: free tables only, confirm names the effect, posts once with an Idempotency-Key", async () => {
    const { onDone } = render();
    await settle();
    expect(calls.map((c) => c.url.replace(/^.*\/api\/v1/, ""))).toEqual(["/tables/floor/", "/orders/?active=1"]);
    const codes = Array.from(document.querySelectorAll(".tm-table__code")).map((e) => e.textContent);
    expect(codes).toEqual(["T5"]);

    click(tableButton("T5"));
    const dialog = document.querySelector('[role="dialog"]') as HTMLElement;
    const title = document.getElementById(dialog.getAttribute("aria-labelledby") || "");
    expect(title?.textContent).toBe("Move ORD-0041 from T3 to T5?");
    expect(document.activeElement?.textContent).toBe("Move to T5");

    click(button("Move to T5"));
    await settle();
    const post = calls.find((c) => c.method === "POST");
    expect(post?.url).toMatch(/\/orders\/o41\/move-table\/$/);
    expect(post?.body).toEqual({ table_id: "t5" });
    expect(post?.headers["Idempotency-Key"]).toMatch(/^[0-9a-f-]{36}$/);
    expect(onDone).toHaveBeenCalledTimes(1);
    expect(onDone.mock.calls[0][0]).toMatchObject({ kind: "move_table", message: "Moved ORD-0041 to T5" });
  });

  it("shows the API message (with Ref) in the sheet and retries with the same key", async () => {
    mutate = () =>
      reply(
        {
          ok: false,
          error: { code: "validation_error", message: "T5 has ORD-0043 open — use Merge." },
          meta: { request_id: "req-9" },
        },
        400,
      );
    const { onDone } = render();
    await settle();
    click(tableButton("T5"));
    click(button("Move to T5"));
    await settle();
    const alert = document.querySelector('.tm-confirm [role="alert"]');
    expect(alert?.textContent).toBe("T5 has ORD-0043 open — use Merge. (Ref: req-9)");
    expect(onDone).not.toHaveBeenCalled();

    click(button("Move to T5"));
    await settle();
    const posts = calls.filter((c) => c.method === "POST");
    expect(posts).toHaveLength(2);
    expect(posts[0].headers["Idempotency-Key"]).toBe(posts[1].headers["Idempotency-Key"]);
  });

  it("Esc goes back from the confirm step, then closes", async () => {
    const { onClose } = render();
    await settle();
    click(tableButton("T5"));
    const dialog = document.querySelector('[role="dialog"]') as HTMLElement;
    key(dialog, "Escape");
    expect(document.querySelector(".tm-confirm")).toBeNull();
    expect(onClose).not.toHaveBeenCalled();
    expect(document.activeElement).toBe(tableButton("T5"));
    key(dialog, "Escape");
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("offline: says so, fetches nothing, offers no targets", async () => {
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
    render();
    await settle();
    expect(calls).toHaveLength(0);
    expect(document.querySelector(".tm-offline")?.textContent).toBe(TABLE_MOVES_OFFLINE_MESSAGE);
    expect(document.querySelectorAll(".tm-table")).toHaveLength(0);
  });

  it("move items: ticked lines preselected, billed lines greyed, emptied source opens the target", async () => {
    mutate = () =>
      reply({
        ok: true,
        data: {
          from_order: { ...ord41, status: "merged", merged_into: "o42" },
          to_order: { ...ord42, lines: [...ord42.lines, line("a"), line("b")] },
        },
      });
    const { onDone } = render({ initialLineIds: ["b", "c"] });
    await settle();
    expect(button("Move items (1)").getAttribute("aria-pressed")).toBe("true");
    const boxes = Array.from(document.querySelectorAll<HTMLInputElement>('.tm-lines input[type="checkbox"]'));
    expect(boxes.map((b) => [b.checked, b.disabled])).toEqual([
      [false, false],
      [true, false],
      [false, true],
    ]);
    expect(document.querySelector(".tm-lines .is-disabled")?.textContent).toContain("On a bill");

    click(boxes[0]);
    const ticket = Array.from(document.querySelectorAll(".tm-ticket")).find((b) => visible(b)) as HTMLButtonElement;
    expect(ticket.textContent).toContain("ORD-0042");
    expect(ticket.textContent).toContain("INR 100.00");
    click(ticket);
    const dialog = document.querySelector('[role="dialog"]') as HTMLElement;
    expect(document.getElementById(dialog.getAttribute("aria-labelledby") || "")?.textContent).toBe(
      "Move 2 items to ORD-0042 (T4)?",
    );
    click(button("Move 2 items"));
    await settle();
    const post = calls.find((c) => c.method === "POST");
    expect(post?.url).toMatch(/\/orders\/o41\/move-lines\/$/);
    expect(post?.body).toEqual({ line_ids: ["a", "b"], to_order_id: "o42" });
    expect(onDone.mock.calls[0][0]).toMatchObject({
      kind: "move_lines",
      movedLineIds: ["a", "b"],
      navigateTo: "/pos/ticket/o42",
    });
  });

  it("merge lists other active tickets with label, number and total", async () => {
    mutate = () => reply({ ok: true, data: { ...ord41, table_label: "T3+T4" } });
    const { onDone } = render();
    await settle();
    click(button("Merge"));
    const rows = Array.from(document.querySelectorAll(".tm-ticket")).filter(visible);
    expect(rows).toHaveLength(1);
    expect(rows[0].querySelector(".tm-ticket__place")?.textContent).toBe("T4");
    click(rows[0]);
    click(button("Merge"));
    await settle();
    const post = calls.find((c) => c.method === "POST");
    expect(post?.url).toMatch(/\/orders\/o41\/merge\/$/);
    expect(post?.body).toEqual({ order_ids: ["o42"] });
    expect(onDone.mock.calls[0][0]).toMatchObject({ kind: "merge", message: "Merged ORD-0042 into this ticket" });
  });
});
