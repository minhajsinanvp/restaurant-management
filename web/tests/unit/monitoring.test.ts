import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/apiCore";
import {
  buildEnvelope,
  buildEvent,
  captureException,
  initMonitoring,
  parseDsn,
  parseStack,
  resetMonitoringForTests,
  scrubString,
  scrubUrl,
  shouldIgnore,
} from "@/lib/monitoring/sentry";

const DSN = "https://abc123public@o42.ingest.sentry.io/4507";

afterEach(() => resetMonitoringForTests());

describe("parseDsn", () => {
  it("builds the envelope endpoint with the public key in the query", () => {
    const d = parseDsn(DSN)!;
    expect(d.origin).toBe("https://o42.ingest.sentry.io");
    expect(d.projectId).toBe("4507");
    expect(d.envelopeUrl).toBe(
      "https://o42.ingest.sentry.io/api/4507/envelope/?sentry_key=abc123public&sentry_version=7&sentry_client=meelmate.web%2F1.0.0",
    );
  });
  it("keeps a self-hosted path prefix", () => {
    expect(parseDsn("https://k@sentry.example.com/sentry/12")!.envelopeUrl).toMatch(
      /^https:\/\/sentry\.example\.com\/sentry\/api\/12\/envelope\/\?/,
    );
  });
  it("rejects empty / malformed DSNs", () => {
    expect(parseDsn(undefined)).toBeNull();
    expect(parseDsn("")).toBeNull();
    expect(parseDsn("not a url")).toBeNull();
    expect(parseDsn("https://o42.ingest.sentry.io/4507")).toBeNull(); // no key
    expect(parseDsn("https://k@o42.ingest.sentry.io/abc")).toBeNull(); // no numeric project
    expect(parseDsn("ftp://k@host/1")).toBeNull();
  });
});

describe("scrubbing", () => {
  it("removes auth tokens, PINs, passwords, handoff codes, emails and phones", () => {
    const raw =
      'Authorization: Token 9944b09199c62bcf9418ad846dd0e4bbdfc6ee4b pin=4321 {"password":"hunter22","manager_pin":"9876"} ' +
      "#mmcode=XYZ123 mail owner@cafe.in call +91 9876543210 or 9123456789";
    const out = scrubString(raw);
    expect(out).not.toContain("9944b09199c62bcf9418ad846dd0e4bbdfc6ee4b");
    expect(out).not.toContain("4321");
    expect(out).not.toContain("hunter22");
    expect(out).not.toContain("9876\"");
    expect(out).not.toContain("XYZ123");
    expect(out).not.toContain("owner@cafe.in");
    expect(out).not.toContain("9876543210");
    expect(out).not.toContain("9123456789");
    expect(out).toContain("[email]");
    expect(out).toContain("[phone]");
  });
  it("keeps order UUIDs and amounts readable", () => {
    const msg = "Order 3f2b8c1e-9a7d-4e21-b5f0-1c2d3e4f5a6b total 1250.50";
    expect(scrubString(msg)).toBe(msg);
  });
  it("URLs lose query and fragment", () => {
    expect(scrubUrl("https://democafe.meelmate.in/pos/login?next=/pos/floor#mmcode=SECRET")).toBe(
      "https://democafe.meelmate.in/pos/login",
    );
  });
});

describe("parseStack", () => {
  it("parses Chrome and Safari/Firefox frames, oldest first, without query strings", () => {
    const chrome = [
      "TypeError: x is undefined",
      "    at renderTicket (https://cafe.meelmate.in/_next/static/chunks/app/pos/page-abc.js?dpl=1:10:20)",
      "    at https://cafe.meelmate.in/_next/static/chunks/main.js:1:2",
    ].join("\n");
    const frames = parseStack(chrome);
    expect(frames).toHaveLength(2);
    expect(frames[1]).toMatchObject({
      function: "renderTicket",
      filename: "https://cafe.meelmate.in/_next/static/chunks/app/pos/page-abc.js",
      lineno: 10,
      colno: 20,
    });
    const gecko = "renderTicket@https://cafe.meelmate.in/_next/static/chunks/a.js:3:4";
    expect(parseStack(gecko)[0]).toMatchObject({ function: "renderTicket", lineno: 3, colno: 4 });
    expect(parseStack(undefined)).toEqual([]);
  });
});

describe("shouldIgnore", () => {
  it("drops expected failures, keeps bugs and server errors", () => {
    expect(shouldIgnore(new ApiError(0, "network_error", "offline"))).toBe(true);
    expect(shouldIgnore(new ApiError(403, "permission_denied", "no"))).toBe(true);
    expect(shouldIgnore(new ApiError(400, "validation_error", "bad"))).toBe(true);
    expect(shouldIgnore(new ApiError(500, "server_error", "boom"))).toBe(false);
    expect(shouldIgnore(new ApiError(404, "bad_response", "html"))).toBe(false);
    expect(shouldIgnore(new TypeError("Failed to fetch"))).toBe(true);
    expect(shouldIgnore(new TypeError("x is undefined"))).toBe(false);
  });
});

describe("buildEvent / buildEnvelope", () => {
  it("has no user, tags the surface and API request id, and opts out of IP inference", () => {
    const err = new ApiError(502, "bad_response", "MeelMate had a problem (Ref: rq-7)", "rq-7");
    const ev = buildEvent(err, { digest: "d1" }, { release: "b1", environment: "staging" }, "https://x.test/pos/ticket/1?a=1");
    expect(ev).not.toHaveProperty("user");
    expect(ev.tags).toMatchObject({ surface: "pos", request_id: "rq-7", http_status: "502", error_code: "bad_response" });
    expect(ev.extra).toEqual({ digest: "d1" });
    expect(ev.request.url).toBe("https://x.test/pos/ticket/1");
    expect(ev.release).toBe("b1");
    expect(ev.sdk.settings.infer_ip).toBe("never");
    expect(ev.event_id).toMatch(/^[0-9a-f]{32}$/);

    const env = buildEnvelope(ev, parseDsn(DSN)!).trim().split("\n");
    expect(env).toHaveLength(3);
    expect(JSON.parse(env[0])).toMatchObject({ event_id: ev.event_id, dsn: DSN });
    expect(JSON.parse(env[1])).toEqual({ type: "event" });
    expect(JSON.parse(env[2]).event_id).toBe(ev.event_id);
  });
});

describe("captureException", () => {
  it("is a no-op until initialised with a valid DSN", () => {
    const transport = vi.fn();
    expect(captureException(new Error("boom"))).toBeNull();
    expect(initMonitoring({ dsn: "garbage", transport })).toBe(false);
    expect(captureException(new Error("boom"))).toBeNull();
    expect(transport).not.toHaveBeenCalled();
  });

  it("sends scrubbed events, dedupes repeats and ignores expected errors", () => {
    const transport = vi.fn();
    initMonitoring({ dsn: DSN, release: "b1", transport, pageUrl: () => "https://x.test/kds/board#t" });
    const id = captureException(new Error("PIN 1234 rejected for owner@cafe.in"), { surface: "kds" });
    expect(id).toMatch(/^[0-9a-f]{32}$/);
    expect(transport).toHaveBeenCalledTimes(1);
    const [url, body] = transport.mock.calls[0] as [string, string];
    expect(url).toContain("/api/4507/envelope/");
    expect(body).not.toContain("owner@cafe.in");
    expect(body).toContain('"surface":"kds"');

    expect(captureException(new Error("PIN 1234 rejected for owner@cafe.in"))).toBeNull(); // duplicate
    expect(captureException(new ApiError(0, "network_error", "offline"))).toBeNull();
    expect(transport).toHaveBeenCalledTimes(1);
  });

  it("caps events per page", () => {
    const transport = vi.fn();
    initMonitoring({ dsn: DSN, transport, pageUrl: () => "https://x.test/pos" });
    for (let i = 0; i < 50; i += 1) captureException(new Error(`distinct ${i}`));
    expect(transport).toHaveBeenCalledTimes(20);
  });

  it("never throws, even if the transport does", () => {
    initMonitoring({
      dsn: DSN,
      transport: () => {
        throw new Error("network down");
      },
      pageUrl: () => "https://x.test/",
    });
    expect(() => captureException(new Error("boom"))).not.toThrow();
  });
});
