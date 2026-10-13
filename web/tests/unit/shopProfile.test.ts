import { describe, expect, it } from "vitest";

import { fssaiError, gstinCheckChar, gstinError, upiVpaError } from "@/lib/shopProfile";

describe("shop profile validators (mirror backend apps/core/gst.py)", () => {
  it("computes the GSTIN check character", () => {
    expect(gstinCheckChar("27AAPFU0939F1Z")).toBe("V"); // GSTN published sample
    expect(gstinCheckChar("32ABCDE1234F1Z")).toBe("9");
  });

  it("validates GSTIN format, checksum and state", () => {
    expect(gstinError("")).toBeNull();
    expect(gstinError("32abcde1234f1z9")).toBeNull();
    expect(gstinError("32ABCDE1234F1Z8")).toMatch(/check digit/);
    expect(gstinError("32ABCDE1234F1Z")).toMatch(/15 characters/);
    expect(gstinError("32ABCDE1234F1Z9", "29")).toMatch(/state/);
  });

  it("validates FSSAI and UPI ids", () => {
    expect(fssaiError("11223344556677")).toBeNull();
    expect(fssaiError("1234")).toMatch(/14 digits/);
    expect(upiVpaError("shop@okaxis")).toBeNull();
    expect(upiVpaError("nope")).not.toBeNull();
  });
});
