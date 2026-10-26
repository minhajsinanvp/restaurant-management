/**
 * JSON settings editors (Superadmin → Biometric: profile `settings`, device `overrides`).
 * docs/v2/types/biometric.md § Ops API — "Settings validation". The server is the judge
 * (`validation_error` with `details`); these checks only catch typos before a round trip.
 */

/** Whole JSON limit the API enforces (compact UTF-8). */
export const SETTINGS_MAX_BYTES = 8 * 1024;

export type JsonObject = Record<string, unknown>;

export type SettingsParse = { ok: true; value: JsonObject } | { ok: false; error: string };

function isPlainObject(v: unknown): v is JsonObject {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

/** Pretty JSON for an editor: two-space indent, `{}` for nothing. */
export function prettyJson(value: unknown): string {
  if (value === undefined || value === null) return "{}";
  try {
    return JSON.stringify(value, null, 2) ?? "{}";
  } catch {
    return "{}";
  }
}

/** Compact UTF-8 size, as the server measures it. */
export function jsonBytes(value: unknown): number {
  return new TextEncoder().encode(JSON.stringify(value) ?? "").length;
}

/** Where a `JSON.parse` error points, as "line 3" text when the engine says so. */
function parseErrorText(err: unknown, text: string): string {
  const message = err instanceof Error ? err.message : "";
  const pos = /position (\d+)/i.exec(message);
  if (pos) {
    const index = Number(pos[1]);
    const line = text.slice(0, index).split("\n").length;
    return `This is not valid JSON (near line ${line}). Check for a missing comma, quote or bracket.`;
  }
  const line = /line (\d+)/i.exec(message);
  if (line) {
    return `This is not valid JSON (near line ${line[1]}). Check for a missing comma, quote or bracket.`;
  }
  return "This is not valid JSON. Check for a missing comma, quote or bracket.";
}

/**
 * Parse an editor's text into a settings object. Empty text = `{}` (clears everything).
 * When `allowedKeys` is given (the driver defaults' keys), unknown top-level keys are refused.
 */
export function parseSettingsJson(text: string, allowedKeys?: readonly string[]): SettingsParse {
  const trimmed = text.trim();
  if (!trimmed) return { ok: true, value: {} };
  let value: unknown;
  try {
    value = JSON.parse(trimmed);
  } catch (err) {
    return { ok: false, error: parseErrorText(err, trimmed) };
  }
  if (!isPlainObject(value)) {
    return { ok: false, error: "Settings must be an object in curly braces { … }." };
  }
  const size = jsonBytes(value);
  if (size > SETTINGS_MAX_BYTES) {
    return { ok: false, error: `Too large (${size} bytes). The limit is ${SETTINGS_MAX_BYTES} bytes.` };
  }
  if (allowedKeys && allowedKeys.length > 0) {
    const unknown = Object.keys(value).filter((k) => !allowedKeys.includes(k));
    if (unknown.length > 0) {
      return {
        ok: false,
        error: `Unknown ${unknown.length === 1 ? "setting" : "settings"}: ${unknown.join(", ")}. Allowed: ${allowedKeys.join(", ")}.`,
      };
    }
  }
  return { ok: true, value };
}

/** Key-order-insensitive JSON equality (to tell whether an editor changed anything). */
export function sameJson(a: unknown, b: unknown): boolean {
  return stableStringify(a) === stableStringify(b);
}

function stableStringify(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(stableStringify).join(",")}]`;
  if (isPlainObject(value)) {
    const keys = Object.keys(value).sort();
    return `{${keys.map((k) => `${JSON.stringify(k)}:${stableStringify(value[k])}`).join(",")}}`;
  }
  return JSON.stringify(value ?? null);
}

export type FieldMessages = { field: string; messages: string[] };

/**
 * Flatten a server `error.details` into field → messages, e.g.
 * `{overrides: ["commands_per_poll: whole number 1–20"]}` or nested
 * `{settings: {options: ["…"]}}` → `settings.options`. Plain strings land on "".
 */
export function detailMessages(details: unknown, prefix = ""): FieldMessages[] {
  if (details === null || details === undefined) return [];
  if (typeof details === "string") return details.trim() ? [{ field: prefix, messages: [details] }] : [];
  if (typeof details === "number" || typeof details === "boolean") {
    return [{ field: prefix, messages: [String(details)] }];
  }
  if (Array.isArray(details)) {
    const own: string[] = [];
    const nested: FieldMessages[] = [];
    for (const item of details) {
      if (typeof item === "string" || typeof item === "number") own.push(String(item));
      else nested.push(...detailMessages(item, prefix));
    }
    return own.length > 0 ? [{ field: prefix, messages: own }, ...nested] : nested;
  }
  if (isPlainObject(details)) {
    const out: FieldMessages[] = [];
    for (const [key, value] of Object.entries(details)) {
      const field = key === "non_field_errors" ? prefix : prefix ? `${prefix}.${key}` : key;
      out.push(...detailMessages(value, field));
    }
    return out;
  }
  return [];
}

/** Messages for one field and anything under it (`overrides`, `overrides.options`, …). */
export function messagesFor(list: FieldMessages[], field: string): string[] {
  return list
    .filter((f) => f.field === field || f.field.startsWith(`${field}.`))
    .flatMap((f) => (f.field === field ? f.messages : f.messages.map((m) => `${f.field.slice(field.length + 1)}: ${m}`)));
}

/** Messages not covered by any of `fields` (shown at the top of the form). */
export function otherMessages(list: FieldMessages[], fields: readonly string[]): string[] {
  return list
    .filter((f) => !fields.some((name) => f.field === name || f.field.startsWith(`${name}.`)))
    .flatMap((f) => (f.field ? f.messages.map((m) => `${f.field}: ${m}`) : f.messages));
}
