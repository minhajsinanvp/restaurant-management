import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const refresh = vi.fn();
vi.mock("next/navigation", () => ({
  useRouter: () => ({ refresh, push: vi.fn(), replace: vi.fn() }),
  usePathname: () => "/pos/ticket/abc",
}));
const reportError = vi.fn();
vi.mock("@/lib/monitoring", () => ({ reportError: (...args: unknown[]) => reportError(...args) }));

import { NotFoundView } from "@/components/system/NotFoundView";
import { SurfaceError, type BoundaryError } from "@/components/system/SurfaceError";
import { ApiError, TENANT_SUSPENDED_MESSAGE } from "@/lib/apiCore";

let root: Root | null = null;
let host: HTMLElement | null = null;

function render(el: ReturnType<typeof createElement>) {
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
  act(() => root!.render(el));
  return host;
}

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  refresh.mockReset();
  reportError.mockReset();
});

afterEach(() => {
  if (root) act(() => root!.unmount());
  host?.remove();
  root = null;
  host = null;
});

describe("SurfaceError (segment error.tsx body)", () => {
  it("shows friendly copy, no stack, retry + back to floor, and reports once", () => {
    const err: BoundaryError = Object.assign(new TypeError("Cannot read properties of undefined (reading 'x')"), {
      digest: "1234567",
    });
    const reset = vi.fn();
    const el = render(createElement(SurfaceError, { error: err, reset, surface: "pos" }));

    expect(el.querySelector("h1")?.textContent).toBe("Something went wrong");
    expect(el.textContent).not.toContain("Cannot read properties");
    expect(el.textContent).not.toContain("at ");
    expect(el.textContent).toContain("Support reference: 1234567");
    const back = el.querySelector<HTMLAnchorElement>("a.status-page__btn");
    expect(back?.textContent).toBe("Back to floor");
    expect(back?.getAttribute("href")).toBe("/pos/floor");
    expect(el.querySelector(".status-page")?.getAttribute("data-tone")).toBe("dark");
    expect(reportError).toHaveBeenCalledWith(err, { surface: "pos", digest: "1234567" });

    act(() => el.querySelector<HTMLButtonElement>("button.status-page__btn")!.click());
    expect(refresh).toHaveBeenCalledTimes(1);
    expect(reset).toHaveBeenCalledTimes(1);
  });

  it("an ApiError shows its staff-facing message (with request ref)", () => {
    const err = new ApiError(403, "tenant_suspended", `${TENANT_SUSPENDED_MESSAGE} (Ref: rq-5)`, "rq-5");
    const el = render(createElement(SurfaceError, { error: err, reset: vi.fn(), surface: "admin" }));
    expect(el.querySelector("h1")?.textContent).toBe("That didn't work");
    expect(el.textContent).toContain(`${TENANT_SUSPENDED_MESSAGE} (Ref: rq-5)`);
    expect(el.querySelector("a.status-page__btn")?.getAttribute("href")).toBe("/admin/dashboard");
  });

  it("offline device → offline copy", () => {
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
    const el = render(createElement(SurfaceError, { error: new Error("x"), reset: vi.fn(), surface: "kds" }));
    expect(el.querySelector("h1")?.textContent).toBe("You're offline");
    expect(el.querySelector("a.status-page__btn")?.getAttribute("href")).toBe("/kds/board");
  });
});

describe("NotFoundView", () => {
  it("links back to the surface of the missing URL", () => {
    const el = render(createElement(NotFoundView));
    expect(el.querySelector("h1")?.textContent).toBe("Page not found");
    expect(el.querySelector("a.status-page__btn")?.getAttribute("href")).toBe("/pos/floor");
  });
});
