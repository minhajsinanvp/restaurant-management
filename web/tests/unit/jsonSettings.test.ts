// JSON settings editors (Superadmin → Biometric: profile settings, device overrides).
// docs/v2/types/biometric.md § Ops API — "Settings validation" (web/src/lib/jsonSettings.ts).
import { describe, expect, it } from "vitest";

import {
  detailMessages,
  jsonBytes,
  messagesFor,
  otherMessages,
  parseSettingsJson,
  prettyJson,
  sameJson,
  SETTINGS_MAX_BYTES,
} from "@/lib/jsonSettings";

const KEYS = ["options", "commands", "line_ending", "commands_per_poll", "log_heartbeats"];

describe("parseSettingsJson", () => {
  it("treats empty text as {} (clears everything)", () => {
    expect(parseSettingsJson("")).toEqual({ ok: true, value: {} });
    expect(parseSettingsJson("   \n")).toEqual({ ok: true, value: {} });
  });

  it("accepts an object, nulls included (null removes a key)", () => {
    const res = parseSettingsJson('{"options": {"Delay": "10", "Realtime": null}, "line_ending": "\\n"}', KEYS);
    expect(res).toEqual({ ok: true, value: { options: { Delay: "10", Realtime: null }, line_ending: "\n" } });
  });

  it("explains invalid JSON with a line when it can", () => {
    const res = parseSettingsJson('{\n  "options": {\n    "Delay": "10",\n  }\n}');
    expect(res.ok).toBe(false);
    if (!res.ok) expect(res.error).toMatch(/not valid JSON/);
  });

  it("refuses anything but an object", () => {
    for (const text of ["[]", "null", "12", '"x"', "true"]) {
      const res = parseSettingsJson(text);
      expect(res.ok).toBe(false);
      if (!res.ok) expect(res.error).toMatch(/must be an object/);
    }
  });

  it("refuses unknown top-level keys when the allowed keys are known", () => {
    const res = parseSettingsJson('{"options": {}, "colour": "red", "size": 2}', KEYS);
    expect(res.ok).toBe(false);
    if (!res.ok) {
      expect(res.error).toMatch(/Unknown settings: colour, size/);
      expect(res.error).toMatch(/Allowed: options, commands/);
    }
    // Without allowed keys only the shape is checked.
    expect(parseSettingsJson('{"colour": "red"}').ok).toBe(true);
  });

  it("refuses more than 8 KB", () => {
    const big = JSON.stringify({ options: { Long: "x".repeat(SETTINGS_MAX_BYTES) } });
    const res = parseSettingsJson(big);
    expect(res.ok).toBe(false);
    if (!res.ok) expect(res.error).toMatch(/Too large/);
  });

  it("measures size in UTF-8 bytes", () => {
    expect(jsonBytes({ a: "ഹ" })).toBe('{"a":"ഹ"}'.length + 2);
  });
});

describe("prettyJson / sameJson", () => {
  it("pretty prints with two spaces and {} for nothing", () => {
    expect(prettyJson({ a: 1 })).toBe('{\n  "a": 1\n}');
    expect(prettyJson(null)).toBe("{}");
    expect(prettyJson(undefined)).toBe("{}");
    expect(prettyJson({ line_ending: "\r\n" })).toBe('{\n  "line_ending": "\\r\\n"\n}');
  });

  it("compares ignoring key order", () => {
    expect(sameJson({ a: 1, b: { c: [1, 2], d: null } }, { b: { d: null, c: [1, 2] }, a: 1 })).toBe(true);
    expect(sameJson({ a: 1 }, { a: "1" })).toBe(false);
    expect(sameJson({ a: [1, 2] }, { a: [2, 1] })).toBe(false);
    expect(sameJson({}, {})).toBe(true);
  });
});

describe("server error details", () => {
  it("flattens field lists, nested objects and plain strings", () => {
    const list = detailMessages({
      overrides: ["commands_per_poll: whole number 1–20", "options.1x: key must be a letter"],
      settings: { options: ["bad"] },
      non_field_errors: ["Profile and driver don't match"],
    });
    expect(list).toEqual([
      { field: "overrides", messages: ["commands_per_poll: whole number 1–20", "options.1x: key must be a letter"] },
      { field: "settings.options", messages: ["bad"] },
      { field: "", messages: ["Profile and driver don't match"] },
    ]);
    expect(detailMessages("Broken")).toEqual([{ field: "", messages: ["Broken"] }]);
    expect(detailMessages(null)).toEqual([]);
    expect(detailMessages(["a", { name: ["b"] }])).toEqual([
      { field: "", messages: ["a"] },
      { field: "name", messages: ["b"] },
    ]);
  });

  it("picks messages for one field (and its children)", () => {
    const list = detailMessages({ settings: ["too big"], "settings.options": ["bad key"], name: ["required"] });
    expect(messagesFor(list, "settings")).toEqual(["too big", "options: bad key"]);
    expect(messagesFor(list, "name")).toEqual(["required"]);
    expect(messagesFor(list, "code")).toEqual([]);
  });

  it("leaves the rest for the top of the form", () => {
    const list = detailMessages({ settings: ["x"], tenant_id: ["Shop not found"], detail: "odd" });
    expect(otherMessages(list, ["settings", "name"])).toEqual(["tenant_id: Shop not found", "detail: odd"]);
    expect(otherMessages(detailMessages(["plain"]), ["settings"])).toEqual(["plain"]);
  });
});
