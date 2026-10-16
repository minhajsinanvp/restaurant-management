import { act, createElement, useState } from "react";
import { afterEach, describe, expect, it } from "vitest";

import { useConfirmDialog, type ConfirmOptions } from "@/lib/ui/useConfirmDialog";

import { click, flush, key, mount, tap, type Mounted } from "./renderHelpers";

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

type Result = { value: boolean | string | null | undefined };

function Harness({ opts, result, mode }: { opts: ConfirmOptions & { label?: string }; result: Result; mode: "confirm" | "prompt" }) {
  const { confirm, prompt, dialog } = useConfirmDialog();
  const [, force] = useState(0);
  return createElement(
    "div",
    null,
    createElement(
      "button",
      {
        id: "opener",
        onClick: async () => {
          result.value =
            mode === "confirm"
              ? await confirm(opts)
              : await prompt({ ...opts, label: opts.label || "Value", validate: (v) => (v.length < 3 ? "Too short" : null) });
          force((n) => n + 1);
        },
      },
      "Open",
    ),
    dialog,
  );
}

function open(opts: ConfirmOptions & { label?: string }, mode: "confirm" | "prompt" = "confirm") {
  const result: Result = { value: undefined };
  mounted = mount(Harness, { opts, result, mode });
  const opener = document.getElementById("opener") as HTMLButtonElement;
  opener.focus();
  click(opener);
  return { result, opener };
}

describe("useConfirmDialog / ConfirmSheet", () => {
  it("renders an accessible alertdialog with title and body", () => {
    open({ title: "Remove table T4?", body: "It leaves the floor.", confirmLabel: "Remove" });
    const dlg = document.querySelector('[role="alertdialog"]') as HTMLElement;
    expect(dlg).toBeTruthy();
    expect(dlg.getAttribute("aria-modal")).toBe("true");
    const title = document.getElementById(dlg.getAttribute("aria-labelledby") || "");
    expect(title?.textContent).toBe("Remove table T4?");
    const desc = document.getElementById(dlg.getAttribute("aria-describedby") || "");
    expect(desc?.textContent).toBe("It leaves the floor.");
  });

  it("Enter confirms a non-destructive dialog (focus starts on the confirm button)", async () => {
    const { result, opener } = open({ title: "Generate password?", confirmLabel: "Generate" });
    expect(document.activeElement?.textContent).toBe("Generate");
    // Enter on a focused button activates it natively; jsdom doesn't, so press on the card.
    const card = document.querySelector('[role="alertdialog"]') as HTMLElement;
    card.focus();
    key(card, "Enter");
    await flush();
    expect(result.value).toBe(true);
    expect(document.querySelector('[role="alertdialog"]')).toBeNull();
    expect(document.activeElement).toBe(opener);
  });

  it("destructive dialogs start on Cancel and Escape cancels, returning focus", async () => {
    const { result, opener } = open({ title: "Delete?", confirmLabel: "Delete", danger: true });
    expect(document.activeElement?.textContent).toBe("Cancel");
    const confirmBtn = [...document.querySelectorAll("button")].find((b) => b.textContent === "Delete");
    expect(confirmBtn?.className).toContain("is-danger");
    key(document.activeElement as HTMLElement, "Escape");
    await flush();
    expect(result.value).toBe(false);
    expect(document.activeElement).toBe(opener);
  });

  it("traps Tab inside the dialog", () => {
    open({ title: "Delete?", confirmLabel: "Delete", danger: true });
    const buttons = [...document.querySelectorAll('[role="alertdialog"] button')] as HTMLButtonElement[];
    buttons[buttons.length - 1].focus();
    key(buttons[buttons.length - 1], "Tab");
    expect(document.activeElement).toBe(buttons[0]);
    key(buttons[0], "Tab", { shiftKey: true });
    expect(document.activeElement).toBe(buttons[buttons.length - 1]);
  });

  it("a tap on the backdrop cancels; a tap inside the card does not", async () => {
    const { result } = open({ title: "Leave?", confirmLabel: "Leave" });
    const card = document.querySelector('[role="alertdialog"]') as HTMLElement;
    tap(card);
    expect(document.querySelector('[role="alertdialog"]')).toBeTruthy();
    tap(card.parentElement as HTMLElement);
    await flush();
    expect(result.value).toBe(false);
  });

  it("prompt returns the typed value and blocks invalid input", async () => {
    const { result } = open({ title: "New password", confirmLabel: "Set", label: "Password" }, "prompt");
    const input = document.querySelector("input") as HTMLInputElement;
    expect(document.activeElement).toBe(input);
    const setBtn = [...document.querySelectorAll("button")].find((b) => b.textContent === "Set") as HTMLButtonElement;
    expect(setBtn.disabled).toBe(true);
    act(() => {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
      setter.call(input, "secret-1");
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
    expect(setBtn.disabled).toBe(false);
    key(input, "Enter");
    await flush();
    expect(result.value).toBe("secret-1");
  });

  it("prompt Escape resolves null", async () => {
    const { result } = open({ title: "Name", confirmLabel: "OK" }, "prompt");
    key(document.querySelector("input") as HTMLInputElement, "Escape");
    await flush();
    expect(result.value).toBeNull();
  });
});
