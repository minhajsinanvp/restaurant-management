"use client";

import { parseSettingsJson, prettyJson } from "@/lib/jsonSettings";

/**
 * A JSON settings editor (profile `settings`, device `overrides`): monospace textarea, a live
 * "is this valid JSON" check, a Tidy button, and the server's per-field errors under it.
 */
export function JsonSettingsField({
  id,
  label,
  help,
  value,
  onChange,
  allowedKeys,
  serverErrors,
  disabled,
}: {
  id: string;
  label: string;
  help: string;
  value: string;
  onChange: (text: string) => void;
  /** Top-level keys the driver knows (from its defaults); unknown ones are flagged. */
  allowedKeys?: readonly string[];
  /** Messages from the API's `error.details` for this field. */
  serverErrors: string[];
  disabled?: boolean;
}) {
  const parsed = parseSettingsJson(value, allowedKeys);
  const helpId = `${id}-help`;
  const errorId = `${id}-errors`;
  const errors = [...(parsed.ok ? [] : [parsed.error]), ...serverErrors];

  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <textarea
        id={id}
        className="ops-bio-json"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        spellCheck={false}
        autoCapitalize="off"
        autoCorrect="off"
        autoComplete="off"
        rows={10}
        disabled={disabled}
        aria-invalid={errors.length > 0 ? true : undefined}
        aria-describedby={`${helpId}${errors.length > 0 ? ` ${errorId}` : ""}`}
      />
      <div className="ops-bio-json-tools">
        <button
          type="button"
          className="ops-bio-toggle"
          disabled={disabled || !parsed.ok}
          onClick={() => parsed.ok && onChange(prettyJson(parsed.value))}
        >
          Tidy
        </button>
        <span id={helpId} className="muted">
          {help}
        </span>
      </div>
      {errors.length > 0 ? (
        <ul id={errorId} className="ops-bio-errors" role="alert">
          {errors.map((e) => (
            <li key={e}>{e}</li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

/** Read-only JSON (effective settings, driver defaults) in a collapsible box. */
export function ReadOnlyJson({
  title,
  note,
  value,
  open = false,
}: {
  title: string;
  note?: string;
  value: unknown;
  open?: boolean;
}) {
  return (
    <details className="ops-bio-readonly" open={open}>
      <summary>{title}</summary>
      {note ? <p className="muted">{note}</p> : null}
      {/* Scrollable box: focusable so keyboard users can scroll it. */}
      <pre className="ops-bio-pre" role="region" aria-label={title} tabIndex={0}>
        {prettyJson(value)}
      </pre>
    </details>
  );
}
