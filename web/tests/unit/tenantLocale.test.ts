import { afterEach, beforeEach, describe, expect, it } from "vitest";

import {
  deviceTimeZone,
  rememberTenantLocale,
  resetTenantLocaleCache,
  tenantCurrency,
  tenantDayEndHour,
  tenantTimeZone,
} from "@/lib/tenantLocale";

const KEY = "meelmate.tenant_locale";

beforeEach(() => {
  localStorage.clear();
  resetTenantLocaleCache();
});

afterEach(() => {
  localStorage.clear();
  resetTenantLocaleCache();
});

describe("tenantLocale", () => {
  it("falls back to the device timezone and INR before /tenant/me/ loads", () => {
    expect(tenantTimeZone()).toBe(deviceTimeZone());
    expect(tenantCurrency()).toBe("INR");
  });

  it("remembers the shop's timezone and currency and persists them", () => {
    rememberTenantLocale({ slug: "democafe", timezone: "Asia/Dubai", currency_code: "aed" });
    expect(tenantTimeZone()).toBe("Asia/Dubai");
    expect(tenantCurrency()).toBe("AED");

    resetTenantLocaleCache(); // simulate a reload: values come back from storage
    expect(tenantTimeZone()).toBe("Asia/Dubai");
    expect(JSON.parse(localStorage.getItem(KEY) || "{}").slug).toBe("democafe");
  });

  it("ignores responses without locale fields or with an invalid timezone", () => {
    rememberTenantLocale({ slug: "a", timezone: "Asia/Kolkata", currency_code: "INR" });
    rememberTenantLocale({ slug: "b" });
    rememberTenantLocale({ slug: "c", timezone: "Mars/Olympus", currency_code: "USD" });
    expect(tenantTimeZone()).toBe("Asia/Kolkata");
    expect(tenantCurrency()).toBe("INR");
  });

  it("survives corrupt storage", () => {
    localStorage.setItem(KEY, "{not json");
    expect(tenantTimeZone()).toBe(deviceTimeZone());
    expect(tenantCurrency()).toBe("INR");
  });
});


describe("tenantDayEndHour (business-day.md)", () => {
  it("defaults to 5 and keeps a valid shop hour across reloads", () => {
    expect(tenantDayEndHour()).toBe(5);
    rememberTenantLocale({ timezone: "Asia/Kolkata", currency_code: "INR", day_end_hour: 3 });
    resetTenantLocaleCache();
    expect(tenantDayEndHour()).toBe(3);
  });

  it("ignores a bad hour", () => {
    rememberTenantLocale({ timezone: "Asia/Kolkata", currency_code: "INR", day_end_hour: 12 });
    expect(tenantDayEndHour()).toBe(5);
  });
});
