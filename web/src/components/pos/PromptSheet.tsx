"use client";

import "@/styles/manager-pin.css";

import { useId, useRef, useState, type HTMLAttributes, type ReactNode } from "react";

import { useBackdropDismiss } from "@/lib/ui/useBackdropDismiss";
import { useDialog } from "@/lib/useDialog";

/**
 * In-app text prompt (replaces window.prompt). Same look and keyboard model as
 * ConfirmSheet: Enter submits when valid, Esc cancels, focus starts in the field.
 */
export function PromptSheet({
  title,
  children,
  label,
  defaultValue = "",
  placeholder,
  inputMode,
  maxLength = 255,
  confirmLabel,
  cancelLabel = "Cancel",
  danger = false,
  busy = false,
  validate,
  onConfirm,
  onCancel,
}: {
  title: string;
  children?: ReactNode;
  label: string;
  defaultValue?: string;
  placeholder?: string;
  inputMode?: HTMLAttributes<HTMLInputElement>["inputMode"];
  maxLength?: number;
  confirmLabel: string;
  cancelLabel?: string;
  danger?: boolean;
  busy?: boolean;
  /** Return an error message to block submit, or null when the value is OK. */
  validate?: (value: string) => string | null;
  onConfirm: (value: string) => void;
  onCancel: () => void;
}) {
  const titleId = useId();
  const descId = useId();
  const inputId = useId();
  const errId = useId();
  const [value, setValue] = useState(defaultValue);
  const [touched, setTouched] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const cardRef = useRef<HTMLDivElement>(null);
  useDialog(cardRef, onCancel, { initialFocus: inputRef, canClose: !busy });
  const backdrop = useBackdropDismiss(onCancel, !busy);

  const problem = validate ? validate(value) : null;
  const showProblem = touched && !!problem;

  return (
    <div className="mpin-backdrop" role="presentation" {...backdrop}>
      <div
        ref={cardRef}
        className="mpin-card is-sheet"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={children ? descId : undefined}
        tabIndex={-1}
      >
        <h2 id={titleId} className="mpin-title">
          {title}
        </h2>
        {children ? (
          <div id={descId} className="mpin-desc mpin-body">
            {children}
          </div>
        ) : null}
        <label htmlFor={inputId} className="mpin-label">
          {label}
        </label>
        <input
          ref={inputRef}
          id={inputId}
          className="mpin-input"
          value={value}
          placeholder={placeholder}
          inputMode={inputMode}
          maxLength={maxLength}
          autoComplete="off"
          aria-invalid={showProblem}
          aria-describedby={showProblem ? errId : undefined}
          onChange={(e) => {
            setValue(e.target.value);
            setTouched(true);
          }}
          onFocus={(e) => e.currentTarget.select()}
        />
        {showProblem ? (
          <div id={errId} className="mpin-status is-error" role="alert">
            {problem}
          </div>
        ) : null}
        <div className="mpin-actions">
          <button type="button" className="mpin-btn is-ghost" onClick={onCancel} disabled={busy}>
            {cancelLabel}
          </button>
          <button
            type="button"
            className={`mpin-btn is-primary${danger ? " is-danger" : ""}`}
            disabled={busy || !!problem}
            onClick={() => onConfirm(value)}
            data-dialog-primary
          >
            {busy ? "Working…" : confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}
