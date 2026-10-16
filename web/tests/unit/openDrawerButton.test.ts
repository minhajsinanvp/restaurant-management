import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { click, flush, mount, type Mounted } from "./renderHelpers";

const prompt = vi.fn();
vi.mock("@/lib/managerApproval", async (orig) => {
  const real = await orig<typeof import("@/lib/managerApproval")>();
  return { ...real, promptManagerApproval: (...args: unknown[]) => prompt(...args) };
});

import { OpenDrawerButton } from "@/components/pos/OpenDrawerButton";

Object.defineProperty(HTMLElement.prototype, "getClientRects", {
  configurable: true,
  value() {
    return [{ width: 1, height: 1 }];
  },
});

type Call = { url: string; method: string; headers: Record<string, string>; body: unknown };

function settings(enabled: boolean) {
  return {
    print_job_timeout_seconds: 15,
    print_bill_on_close: true,
    print_kot_on_send: true,
    branches: [
      {
        branch_id: "b1",
        branch_name: "Main",
        branch_code: "main",
        is_default: true,
        cash_drawer_enabled: enabled,
        drawer_pin: 0,
      },
    ],
  };
}

function json(status: number, body: unknown) {
  return Promise.resolve(
    new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }),
  );
}

let mounted: Mounted | null = null;
let calls: Call[] = [];

function mockFetch(handler: (call: Call) => Promise<Response>) {
  calls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init: RequestInit = {}) => {
      const call: Call = {
        url,
        method: init.method || "GET",
        headers: (init.headers || {}) as Record<string, string>,
        body: init.body ? JSON.parse(String(init.body)) : undefined,
      };
      calls.push(call);
      return handler(call);
    }),
  );
}

beforeEach(() => {
  localStorage.setItem("meelmate.pos.tenant_slug", "democafe");
  localStorage.setItem("meelmate.pos.token", "t0ken");
  prompt.mockReset();
});

afterEach(() => {
  mounted?.unmount();
  mounted = null;
  document.body.innerHTML = "";
  localStorage.clear();
  vi.unstubAllGlobals();
});

function buttonByText(text: string): HTMLButtonElement {
  const btn = [...document.querySelectorAll("button")].find((b) => b.textContent?.trim() === text);
  if (!btn) throw new Error(`no button ${text}`);
  return btn as HTMLButtonElement;
}

describe("OpenDrawerButton", () => {
  it("hides itself when the branch drawer is off", async () => {
    mockFetch(() => json(200, { ok: true, data: settings(false) }));
    mounted = mount(OpenDrawerButton, {});
    await flush();
    await flush();
    expect(mounted.container.querySelector("button")).toBeNull();
  });

  it("asks a reason, then a manager PIN on 403, and retries with the approval header", async () => {
    let opens = 0;
    mockFetch((call) => {
      if (call.url.endsWith("/print-jobs/settings/")) return json(200, { ok: true, data: settings(true) });
      opens += 1;
      if (opens === 1) {
        return json(403, {
          ok: false,
          data: null,
          error: { code: "manager_approval_required", message: "Manager approval required for this action." },
        });
      }
      return json(201, { ok: true, data: { print_job_id: "j1", status: "pending", reason: "Count float" } });
    });
    prompt.mockResolvedValue({ approval_token: "tok-1", action: "open_drawer", approver: { id: "m", name: "mgr" }, expires_in: 120 });
    const onOpened = vi.fn();
    mounted = mount(OpenDrawerButton, { onOpened });
    await flush();
    await flush();
    click(buttonByText("Open drawer"));
    click(buttonByText("Count float"));
    const confirm = document.querySelector("[data-dialog-primary]") as HTMLButtonElement;
    click(confirm);
    for (let i = 0; i < 6; i += 1) await flush();

    const posts = calls.filter((c) => c.method === "POST");
    expect(posts).toHaveLength(2);
    expect(posts[0].url).toContain("/print-jobs/drawer/open/");
    expect(posts[0].body).toEqual({ reason: "Count float" });
    expect(posts[0].headers["X-Manager-Approval"]).toBeUndefined();
    expect(posts[1].headers["X-Manager-Approval"]).toBe("tok-1");
    expect(prompt).toHaveBeenCalledWith("open_drawer", expect.objectContaining({ client: "pos" }));
    expect(onOpened).toHaveBeenCalledWith(expect.objectContaining({ print_job_id: "j1" }));
    expect(document.body.textContent).toContain("Drawer kick sent");
  });

  it("shows the server error when the drawer was turned off meanwhile", async () => {
    mockFetch((call) => {
      if (call.url.endsWith("/print-jobs/settings/")) return json(200, { ok: true, data: settings(true) });
      return json(409, {
        ok: false,
        data: null,
        error: { code: "cash_drawer_disabled", message: "The cash drawer is turned off for this branch." },
      });
    });
    mounted = mount(OpenDrawerButton, { hideWhenDisabled: false });
    await flush();
    await flush();
    click(buttonByText("Open drawer"));
    click(buttonByText("Check drawer"));
    click(document.querySelector("[data-dialog-primary]") as HTMLButtonElement);
    for (let i = 0; i < 4; i += 1) await flush();
    expect(document.querySelector('[role="alert"]')?.textContent).toContain("turned off");
    expect(prompt).not.toHaveBeenCalled();
  });
});
