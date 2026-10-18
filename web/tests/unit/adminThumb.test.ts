import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { AdminThumb } from "@/components/admin/AdminThumb";

let root: Root | null = null;
let host: HTMLElement | null = null;

const fallback = createElement("span", { className: "placeholder" }, "no photo");

function render(src: string | null) {
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
  act(() => root!.render(createElement(AdminThumb, { src, className: "thumb", fallback })));
  return host;
}

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
});

afterEach(() => {
  if (root) act(() => root!.unmount());
  host?.remove();
  root = null;
  host = null;
});

describe("AdminThumb", () => {
  it("shows the placeholder when there is no photo", () => {
    const el = render(null);
    expect(el.querySelector("img")).toBeNull();
    expect(el.querySelector(".placeholder")).not.toBeNull();
  });

  it("swaps a photo that fails to load (e.g. /media/ 404) for the placeholder", () => {
    const el = render("https://api.example.test/media/catalog/x.png");
    const img = el.querySelector("img");
    expect(img?.getAttribute("src")).toBe("https://api.example.test/media/catalog/x.png");
    expect(img?.className).toBe("thumb");

    act(() => img!.dispatchEvent(new Event("error")));
    expect(el.querySelector("img")).toBeNull();
    expect(el.querySelector(".placeholder")?.textContent).toBe("no photo");
  });

  it("tries again when the photo URL changes", () => {
    const el = render("https://api.example.test/media/a.png");
    act(() => el.querySelector("img")!.dispatchEvent(new Event("error")));
    expect(el.querySelector("img")).toBeNull();

    act(() =>
      root!.render(
        createElement(AdminThumb, { src: "https://api.example.test/media/b.png", fallback }),
      ),
    );
    expect(el.querySelector("img")?.getAttribute("src")).toBe("https://api.example.test/media/b.png");
  });
});
