"use client";

import { useCallback, useEffect, useRef, useState, type HTMLAttributes, type ReactNode } from "react";

import { ConfirmSheet } from "@/components/pos/ConfirmSheet";
import { PromptSheet } from "@/components/pos/PromptSheet";

export type ConfirmOptions = {
  title: string;
  body?: ReactNode;
  confirmLabel?: string;
  cancelLabel?: string;
  /** Destructive action: red confirm button, focus starts on Cancel. */
  danger?: boolean;
};

export type PromptOptions = ConfirmOptions & {
  label: string;
  defaultValue?: string;
  placeholder?: string;
  inputMode?: HTMLAttributes<HTMLInputElement>["inputMode"];
  maxLength?: number;
  validate?: (value: string) => string | null;
};

type Pending =
  | { id: number; kind: "confirm"; opts: ConfirmOptions; resolve: (ok: boolean) => void }
  | { id: number; kind: "prompt"; opts: PromptOptions; resolve: (value: string | null) => void };

type PendingInput =
  | { kind: "confirm"; opts: ConfirmOptions; resolve: (ok: boolean) => void }
  | { kind: "prompt"; opts: PromptOptions; resolve: (value: string | null) => void };

/**
 * Promise-based drop-in for `window.confirm` / `window.prompt`:
 *
 *   const { confirm, dialog } = useConfirmDialog();
 *   if (!(await confirm({ title: "Remove table T4?", danger: true }))) return;
 *   …
 *   return <>{dialog}…</>;
 *
 * Renders the accessible ConfirmSheet / PromptSheet (focus trap, Esc, Enter, focus
 * returns to the button that opened it). One dialog at a time; a second call while one
 * is open cancels the first.
 */
export function useConfirmDialog() {
  const [pending, setPending] = useState<Pending | null>(null);
  const pendingRef = useRef<Pending | null>(null);
  const seq = useRef(0);

  const settle = useCallback((value: boolean | string | null) => {
    const p = pendingRef.current;
    pendingRef.current = null;
    setPending(null);
    if (!p) return;
    if (p.kind === "confirm") p.resolve(value === true);
    else p.resolve(typeof value === "string" ? value : null);
  }, []);

  const open = useCallback(
    (input: PendingInput) => {
      if (pendingRef.current) settle(null);
      seq.current += 1;
      const next = { ...input, id: seq.current } as Pending;
      pendingRef.current = next;
      setPending(next);
    },
    [settle],
  );

  const confirm = useCallback(
    (opts: ConfirmOptions) =>
      new Promise<boolean>((resolve) => open({ kind: "confirm", opts, resolve })),
    [open],
  );

  const prompt = useCallback(
    (opts: PromptOptions) =>
      new Promise<string | null>((resolve) => open({ kind: "prompt", opts, resolve })),
    [open],
  );

  // Unmounting with a dialog open counts as "cancel" so awaiting code never hangs.
  useEffect(() => () => settle(null), [settle]);

  let dialog: ReactNode = null;
  if (pending?.kind === "confirm") {
    const o = pending.opts;
    dialog = (
      <ConfirmSheet
        key={pending.id}
        title={o.title}
        confirmLabel={o.confirmLabel || "OK"}
        cancelLabel={o.cancelLabel}
        danger={o.danger}
        onConfirm={() => settle(true)}
        onCancel={() => settle(false)}
      >
        {o.body}
      </ConfirmSheet>
    );
  } else if (pending?.kind === "prompt") {
    const o = pending.opts;
    dialog = (
      <PromptSheet
        key={pending.id}
        title={o.title}
        label={o.label}
        defaultValue={o.defaultValue}
        placeholder={o.placeholder}
        inputMode={o.inputMode}
        maxLength={o.maxLength}
        validate={o.validate}
        confirmLabel={o.confirmLabel || "OK"}
        cancelLabel={o.cancelLabel}
        danger={o.danger}
        onConfirm={(v) => settle(v)}
        onCancel={() => settle(null)}
      >
        {o.body}
      </PromptSheet>
    );
  }

  return { confirm, prompt, dialog };
}
