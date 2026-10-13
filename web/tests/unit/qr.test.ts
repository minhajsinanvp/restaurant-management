import { describe, expect, it } from "vitest";

import { dataCodewords, encodeQr, formatBits } from "@/lib/qr";

describe("qr encoder (byte mode, ECC M)", () => {
  it("matches the ISO 18004 data-codeword table for M, versions 1–10", () => {
    const expected = [16, 28, 44, 64, 86, 108, 124, 154, 182, 216];
    expect(expected.map((_, i) => dataCodewords(i + 1))).toEqual(expected);
  });

  it("produces the published format-information strings for level M", () => {
    const table = [
      "101010000010010",
      "101000100100101",
      "101111001111100",
      "101101101001011",
      "100010111111001",
      "100000011001110",
      "100111110010111",
      "100101010100000",
    ];
    table.forEach((bits, mask) => {
      expect(formatBits(mask).toString(2).padStart(15, "0")).toBe(bits);
    });
  });

  it("picks the smallest version and draws finder + timing patterns", () => {
    const uri =
      "upi://pay?pa=gstcafe@okaxis&pn=GST%20Cafe&am=284.00&cu=INR&tn=2627-0001";
    const m = encodeQr(uri);
    // 71 bytes → needs > 62 (v4) → version 5 (84 bytes capacity)
    expect(m.version).toBe(5);
    expect(m.size).toBe(37);
    const finderRow = [true, true, true, true, true, true, true, false];
    expect(m.modules[0].slice(0, 8)).toEqual(finderRow);
    expect(m.modules[0].slice(m.size - 8).reverse()).toEqual(finderRow);
    expect(m.modules[3].slice(0, 7)).toEqual([true, false, true, true, true, false, true]);
    for (let i = 8; i < m.size - 8; i += 1) {
      expect(m.modules[6][i]).toBe(i % 2 === 0);
      expect(m.modules[i][6]).toBe(i % 2 === 0);
    }
    expect(m.modules[m.size - 8][8]).toBe(true); // dark module
  });

  it("encodes format bits matching the chosen mask in both copies", () => {
    const m = encodeQr("upi://pay?pa=a@b&am=1.00&cu=INR");
    const fb = formatBits(m.mask);
    const bit = (i: number) => ((fb >>> i) & 1) === 1;
    for (let i = 0; i <= 5; i += 1) expect(m.modules[i][8]).toBe(bit(i));
    for (let i = 0; i < 8; i += 1) expect(m.modules[8][m.size - 1 - i]).toBe(bit(i));
  });

  it("rejects text beyond version 10", () => {
    expect(() => encodeQr("x".repeat(400))).toThrow();
  });
});
