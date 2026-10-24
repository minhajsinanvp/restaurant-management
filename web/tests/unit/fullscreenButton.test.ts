import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { act } from "react";

import { FullscreenButton } from "@/components/FullscreenButton";

import { click, flush, mount, type Mounted } from "./renderHelpers";

let current: Element | null = null;

function setFullscreen(el: Element | null) {
  current = el;
  act(() => {
    document.dispatchEvent(new Event("fullscreenchange"));
  });
}

function stub(enabled: boolean) {
  Object.defineProperty(document, "fullscreenEnabled", { configurable: true, get: () => enabled });
  Object.defineProperty(document, "fullscreenElement", { configurable: true, get: () => current });
}

describe("FullscreenButton", () => {
  let view: Mounted | null = null;
  const request = vi.fn(async () => setFullscreen(document.documentElement));
  const exit = vi.fn(async () => setFullscreen(null));

  beforeEach(() => {
    current = null;
    request.mockClear();
    exit.mockClear();
    Object.defineProperty(document.documentElement, "requestFullscreen", {
      configurable: true,
      value: request,
    });
    Object.defineProperty(document, "exitFullscreen", { configurable: true, value: exit });
  });

  afterEach(() => {
    view?.unmount();
    view = null;
    delete (document as { fullscreenEnabled?: boolean }).fullscreenEnabled;
    delete (document as { fullscreenElement?: Element | null }).fullscreenElement;
  });

  it("renders nothing where the browser can't go full screen", () => {
    stub(false);
    view = mount(FullscreenButton, {});
    expect(view.container.querySelector("button")).toBeNull();
  });

  it("enters, then exits full screen", async () => {
    stub(true);
    view = mount(FullscreenButton, {});
    const button = view.container.querySelector("button")!;
    expect(button.textContent).toContain("Full screen");

    click(button);
    await flush();
    expect(request).toHaveBeenCalledWith({ navigationUI: "hide" });
    expect(button.textContent).toContain("Exit full screen");

    click(button);
    await flush();
    expect(exit).toHaveBeenCalledTimes(1);
    expect(button.textContent).not.toContain("Exit");
  });

  it("follows Esc / the browser's own exit", () => {
    stub(true);
    view = mount(FullscreenButton, {});
    const button = view.container.querySelector("button")!;
    setFullscreen(document.documentElement);
    expect(button.textContent).toContain("Exit full screen");
    setFullscreen(null);
    expect(button.textContent).not.toContain("Exit");
  });

  it("keeps the page usable when the browser refuses", async () => {
    stub(true);
    request.mockImplementationOnce(async () => {
      throw new TypeError("Permissions check failed");
    });
    view = mount(FullscreenButton, {});
    const button = view.container.querySelector("button")!;
    click(button);
    await flush();
    expect(button.textContent).not.toContain("Exit");
  });

  it("uses the webkit API on older Safari", async () => {
    Object.defineProperty(document, "webkitFullscreenEnabled", { configurable: true, value: true });
    Object.defineProperty(document, "webkitFullscreenElement", {
      configurable: true,
      get: () => current,
    });
    delete (document.documentElement as { requestFullscreen?: unknown }).requestFullscreen;
    const webkitRequest = vi.fn(() => {
      current = document.documentElement;
      document.dispatchEvent(new Event("webkitfullscreenchange"));
    });
    Object.defineProperty(document.documentElement, "webkitRequestFullscreen", {
      configurable: true,
      value: webkitRequest,
    });
    view = mount(FullscreenButton, {});
    const button = view.container.querySelector("button")!;
    click(button);
    await flush();
    expect(webkitRequest).toHaveBeenCalledTimes(1);
    expect(button.textContent).toContain("Exit full screen");
    delete (document as { webkitFullscreenEnabled?: boolean }).webkitFullscreenEnabled;
    delete (document as { webkitFullscreenElement?: Element | null }).webkitFullscreenElement;
    delete (document.documentElement as { webkitRequestFullscreen?: unknown }).webkitRequestFullscreen;
  });
});
