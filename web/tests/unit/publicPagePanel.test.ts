// Admin → Shop profile → Public page (docs/v2/types/shop-page.md): components/admin/PublicPagePanel.tsx.
import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { PublicPagePanel } from "@/components/admin/PublicPagePanel";
import { ApiError } from "@/lib/admin/api";
import type { PublicPageSettings } from "@/lib/shopProfile";

import { click, flush, mount, type Mounted } from "./renderHelpers";

const SAVED: PublicPageSettings = {
  enabled: false,
  tagline: "Tasty bites",
  about: "",
  hours: "",
  instagram: "nutmug",
  maps_url: "",
  show_prices: true,
  accent: "",
};

/** Set a React-controlled input's value the way typing does. */
function typeInto(el: HTMLInputElement | HTMLTextAreaElement, value: string) {
  const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  act(() => {
    Object.getOwnPropertyDescriptor(proto, "value")?.set?.call(el, value);
    el.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

function submit(form: HTMLFormElement) {
  act(() => {
    form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
  });
}

type SaveFn = (body: { public_page: Partial<PublicPageSettings> }) => Promise<{ public_page?: PublicPageSettings }>;

let view: Mounted | null = null;

beforeEach(() => {
  vi.stubEnv("NEXT_PUBLIC_TENANT_BASE_DOMAIN", "");
});

afterEach(() => {
  view?.unmount();
  view = null;
});

function setup(opts: { settings?: PublicPageSettings; canEdit?: boolean; save?: SaveFn } = {}) {
  const save = vi.fn<SaveFn>(
    opts.save ??
      (async (body) => ({
        public_page: { ...(opts.settings ?? SAVED), ...body.public_page },
      })),
  );
  const onSaved = vi.fn();
  view = mount(PublicPagePanel, {
    settings: opts.settings ?? SAVED,
    slug: "nutmug",
    canEdit: opts.canEdit ?? true,
    save,
    onSaved,
  });
  const q = <T extends Element>(sel: string) => view!.container.querySelector<T>(sel)!;
  return { save, onSaved, q };
}

describe("PublicPagePanel", () => {
  it("names the shop address and links to the local preview once the page is on", () => {
    const { q } = setup({ settings: { ...SAVED, enabled: true } });
    expect(q(".sp-toggle strong").textContent).toBe("Show public page at nutmug.meelmate.in");
    const link = q<HTMLAnchorElement>(".sp-public__view a");
    expect(link.getAttribute("href")).toBe("/shop?slug=nutmug");
    expect(link.getAttribute("rel")).toContain("noopener");
  });

  it("hides the link while the page is off", () => {
    const { q } = setup();
    expect(q(".sp-public__view a")).toBeNull();
  });

  it("saves the publish switch on its own", async () => {
    const { save, onSaved, q } = setup();
    click(q(".sp-toggle input"));
    await flush();
    expect(save).toHaveBeenCalledWith({ public_page: { enabled: true } });
    expect(onSaved).toHaveBeenCalledWith(expect.objectContaining({ enabled: true }));
  });

  it("sends only the changed content keys", async () => {
    const { save, q } = setup();
    typeInto(q("#pp-hours"), "Every day · 4 pm – 12 am");
    typeInto(q("#pp-instagram"), "@nutmug");
    submit(q("form"));
    await flush();
    expect(save).toHaveBeenCalledWith({ public_page: { hours: "Every day · 4 pm – 12 am" } });
  });

  it("blocks a save with inline client errors", async () => {
    const { save, q } = setup();
    typeInto(q("#pp-maps_url"), "http://maps.example.com");
    submit(q("form"));
    await flush();
    expect(save).not.toHaveBeenCalled();
    expect(q("#pp-maps_url-err").textContent).toMatch(/https/);
    expect(q("#pp-maps_url").getAttribute("aria-invalid")).toBe("true");
  });

  it("shows server errors under the matching field", async () => {
    const save: SaveFn = async () => {
      throw new ApiError(400, "validation_error", "bad", "req-1", {
        "public_page.tagline": "Max 120 characters",
      });
    };
    const { q } = setup({ save });
    typeInto(q("#pp-tagline"), "New tagline");
    submit(q("form"));
    await flush();
    expect(q("#pp-tagline-err").textContent).toBe("Max 120 characters");
    expect(q('.sp-public > [role="alert"]').textContent).toBe("Please fix the highlighted fields");
  });

  it("is read-only for staff who cannot edit", () => {
    const { q } = setup({ canEdit: false });
    expect(q<HTMLInputElement>(".sp-toggle input").disabled).toBe(true);
    expect(q<HTMLInputElement>("#pp-tagline").disabled).toBe(true);
    expect(q('button[type="submit"]')).toBeNull();
  });
});
