import { createElement } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { isEditableTarget, isFunctionKey, shortcutAllowed, useShortcuts } from "@/lib/ui/shortcuts";

import { key, mount, type Mounted } from "./renderHelpers";

let mounted: Mounted | null = null;
afterEach(() => {
  mounted?.unmount();
  mounted = null;
  document.body.innerHTML = "";
});

function el<K extends keyof HTMLElementTagNameMap>(tag: K, attrs: Record<string, string> = {}) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  document.body.appendChild(node);
  return node;
}

function ev(k: string, target: EventTarget, extra: Partial<KeyboardEvent> = {}) {
  return {
    key: k,
    ctrlKey: false,
    metaKey: false,
    altKey: false,
    isComposing: false,
    defaultPrevented: false,
    target,
    ...extra,
  };
}

describe("shortcut guards", () => {
  it("knows function keys", () => {
    expect(isFunctionKey("F2")).toBe(true);
    expect(isFunctionKey("F12")).toBe(true);
    expect(isFunctionKey("F13")).toBe(false);
    expect(isFunctionKey("f")).toBe(false);
  });

  it("treats text fields, selects, textareas and contenteditable as typing", () => {
    expect(isEditableTarget(el("input"))).toBe(true);
    expect(isEditableTarget(el("input", { type: "search" }))).toBe(true);
    expect(isEditableTarget(el("textarea"))).toBe(true);
    expect(isEditableTarget(el("select"))).toBe(true);
    expect(isEditableTarget(el("input", { type: "checkbox" }))).toBe(false);
    expect(isEditableTarget(el("button"))).toBe(false);
    const div = el("div", { contenteditable: "true" });
    Object.defineProperty(div, "isContentEditable", { value: true });
    expect(isEditableTarget(div)).toBe(true);
  });

  it("never hijacks typing: plain keys are ignored in fields, F-keys still work", () => {
    const input = el("input");
    expect(shortcutAllowed(ev("/", input), { dialogOpen: false })).toBe(false);
    expect(shortcutAllowed(ev("?", input), { dialogOpen: false })).toBe(false);
    expect(shortcutAllowed(ev("F2", input), { dialogOpen: false })).toBe(true);
    expect(shortcutAllowed(ev("/", document.body), { dialogOpen: false })).toBe(true);
  });

  it("stands down for modifiers, IME composition and open sheets", () => {
    const body = document.body;
    expect(shortcutAllowed(ev("F2", body, { ctrlKey: true }), { dialogOpen: false })).toBe(false);
    expect(shortcutAllowed(ev("F2", body, { metaKey: true }), { dialogOpen: false })).toBe(false);
    expect(shortcutAllowed(ev("F2", body, { altKey: true }), { dialogOpen: false })).toBe(false);
    expect(shortcutAllowed(ev("/", body, { isComposing: true }), { dialogOpen: false })).toBe(false);
    expect(shortcutAllowed(ev("F2", body), { dialogOpen: true })).toBe(false);
  });

  it("detects an open aria-modal sheet by default", () => {
    const body = document.body;
    expect(shortcutAllowed(ev("F2", body))).toBe(true);
    el("div", { "aria-modal": "true", role: "dialog" });
    expect(shortcutAllowed(ev("F2", body))).toBe(false);
  });
});

describe("useShortcuts", () => {
  function Harness({ handlers }: { handlers: Record<string, () => void> }) {
    useShortcuts(handlers);
    return createElement("input", { id: "field" });
  }

  it("runs the handler, prevents the browser default and ignores auto-repeat", () => {
    const send = vi.fn();
    mounted = mount(Harness, { handlers: { F2: send } });
    const e = new KeyboardEvent("keydown", { key: "F2", bubbles: true, cancelable: true });
    window.dispatchEvent(e);
    expect(send).toHaveBeenCalledTimes(1);
    expect(e.defaultPrevented).toBe(true);
    key(window, "F2", { repeat: true });
    expect(send).toHaveBeenCalledTimes(1);
  });

  it("does not fire `/` while typing in a field", () => {
    const search = vi.fn();
    mounted = mount(Harness, { handlers: { "/": search } });
    const field = document.getElementById("field") as HTMLInputElement;
    key(field, "/");
    expect(search).not.toHaveBeenCalled();
    key(document.body, "/");
    expect(search).toHaveBeenCalledTimes(1);
  });
});
