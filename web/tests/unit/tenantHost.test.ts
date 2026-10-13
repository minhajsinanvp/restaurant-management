// Covers the pure helpers of lib/tenantHost.ts that are stable across the
// in-flight handoff rework (tenantBaseDomain / tenantSlugFromHost / tenantOrigin).
import { beforeEach, describe, expect, it, vi } from "vitest";

import { tenantBaseDomain, tenantOrigin, tenantSlugFromHost } from "@/lib/tenantHost";

beforeEach(() => {
  vi.stubEnv("NEXT_PUBLIC_TENANT_BASE_DOMAIN", "");
});

describe("tenantBaseDomain", () => {
  it("uses the env var when set (leading dot stripped, lowercased)", () => {
    vi.stubEnv("NEXT_PUBLIC_TENANT_BASE_DOMAIN", ".Example.COM");
    expect(tenantBaseDomain("anything.local")).toBe("example.com");
  });

  it("falls back to meelmate.in for meelmate hosts", () => {
    expect(tenantBaseDomain("meelmate.in")).toBe("meelmate.in");
    expect(tenantBaseDomain("democafe.meelmate.in:443")).toBe("meelmate.in");
  });

  it("returns null for localhost / unknown hosts", () => {
    expect(tenantBaseDomain("localhost")).toBeNull();
    expect(tenantBaseDomain("evilmeelmate.in")).toBeNull();
  });
});

describe("tenantSlugFromHost", () => {
  it("extracts the cafe slug from a subdomain", () => {
    expect(tenantSlugFromHost("democafe.meelmate.in")).toBe("democafe");
    expect(tenantSlugFromHost("DemoCafe.MeelMate.in:3000")).toBe("democafe");
  });

  it("returns null on apex, www and reserved labels", () => {
    expect(tenantSlugFromHost("meelmate.in")).toBeNull();
    expect(tenantSlugFromHost("www.meelmate.in")).toBeNull();
    for (const r of ["api", "pos", "admin", "kds", "superadmin", "staging"]) {
      expect(tenantSlugFromHost(`${r}.meelmate.in`)).toBeNull();
    }
  });

  it("rejects nested subdomains and foreign hosts", () => {
    expect(tenantSlugFromHost("a.b.meelmate.in")).toBeNull();
    expect(tenantSlugFromHost("democafe.example.com")).toBeNull();
    expect(tenantSlugFromHost("localhost")).toBeNull();
  });

  it("honours a custom base domain from env", () => {
    vi.stubEnv("NEXT_PUBLIC_TENANT_BASE_DOMAIN", "meelmate.test");
    expect(tenantSlugFromHost("democafe.meelmate.test")).toBe("democafe");
    expect(tenantSlugFromHost("democafe.meelmate.in")).toBeNull();
  });
});

describe("tenantOrigin", () => {
  it("is null when no base domain is configured", () => {
    expect(tenantOrigin("democafe")).toBeNull();
  });

  it("never jumps cross-origin from localhost", () => {
    vi.stubEnv("NEXT_PUBLIC_TENANT_BASE_DOMAIN", "meelmate.in");
    // jsdom default location is http://localhost:3000/
    expect(window.location.hostname).toBe("localhost");
    expect(tenantOrigin("democafe")).toBeNull();
  });
});

// Session handoff (hash token → one-time code) is being reworked by Agent D;
// add tests for takeHandoffCode/handoffUrl once that lands.
