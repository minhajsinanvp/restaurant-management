import { describe, expect, it } from "vitest";

import { receiptPaper } from "@/lib/receipt";

describe("receiptPaper (receipt.md § UI: paper from superadmin, no toggle)", () => {
  it("uses the payload's paper_mm, else 80", () => {
    expect(receiptPaper({ paper_mm: 58 })).toBe("58");
    expect(receiptPaper({ paper_mm: 80 })).toBe("80");
    expect(receiptPaper({})).toBe("80"); // older API
    expect(receiptPaper(null)).toBe("80"); // still loading
    expect(receiptPaper({ paper_mm: 72 as unknown as 58 })).toBe("80");
  });
});
