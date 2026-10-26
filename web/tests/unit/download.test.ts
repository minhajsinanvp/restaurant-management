// Saving API files (CSV exports): filename from Content-Disposition (web/src/lib/download.ts).
import { afterEach, describe, expect, it, vi } from "vitest";

import { filenameFromContentDisposition, saveBlob } from "@/lib/download";

describe("filenameFromContentDisposition", () => {
  it("reads quoted and plain filenames", () => {
    expect(filenameFromContentDisposition('attachment; filename="attendance-2026-10-01-to-2026-10-27.csv"')).toBe(
      "attendance-2026-10-01-to-2026-10-27.csv",
    );
    expect(filenameFromContentDisposition("attachment; filename=report.csv")).toBe("report.csv");
    expect(filenameFromContentDisposition("attachment; filename=report.csv; size=12")).toBe("report.csv");
    expect(filenameFromContentDisposition('ATTACHMENT; FILENAME="Upper.csv"')).toBe("Upper.csv");
  });

  it("prefers the RFC 5987 filename* (UTF-8, percent-encoded)", () => {
    expect(
      filenameFromContentDisposition(
        "attachment; filename=\"fallback.csv\"; filename*=UTF-8''%E0%B4%B9%E0%B4%BE%E0%B4%9C%E0%B4%B0%E0%B5%8D.csv",
      ),
    ).toBe("ഹാജര്.csv");
    expect(filenameFromContentDisposition("attachment; filename*=utf-8'en'a%20b.csv")).toBe("a b.csv");
  });

  it("falls back to the plain name when filename* is badly encoded", () => {
    expect(filenameFromContentDisposition("attachment; filename*=UTF-8''%E0%A4; filename=\"ok.csv\"")).toBe("ok.csv");
  });

  it("unescapes quoted characters", () => {
    expect(filenameFromContentDisposition('attachment; filename="a \\"b\\".csv"')).toBe("a _b_.csv");
  });

  it("strips paths and unsafe characters", () => {
    expect(filenameFromContentDisposition('attachment; filename="../../etc/passwd"')).toBe("passwd");
    expect(filenameFromContentDisposition('attachment; filename="C:\\\\temp\\\\x.csv"')).toBe("x.csv");
    expect(filenameFromContentDisposition('attachment; filename="a:b*c?.csv"')).toBe("a_b_c_.csv");
    expect(filenameFromContentDisposition('attachment; filename="...hidden.csv"')).toBe("hidden.csv");
  });

  it("is null when there is no usable name", () => {
    expect(filenameFromContentDisposition(null)).toBeNull();
    expect(filenameFromContentDisposition("")).toBeNull();
    expect(filenameFromContentDisposition("inline")).toBeNull();
    expect(filenameFromContentDisposition('attachment; filename=""')).toBeNull();
  });
});

describe("saveBlob", () => {
  const original = { create: URL.createObjectURL, revoke: URL.revokeObjectURL };

  afterEach(() => {
    URL.createObjectURL = original.create;
    URL.revokeObjectURL = original.revoke;
    vi.useRealTimers();
  });

  it("clicks a temporary link with the filename, then frees the URL", () => {
    vi.useFakeTimers();
    const revoke = vi.fn();
    URL.createObjectURL = vi.fn(() => "blob:x") as unknown as typeof URL.createObjectURL;
    URL.revokeObjectURL = revoke as unknown as typeof URL.revokeObjectURL;
    let seen: { href: string; download: string; inDom: boolean } | null = null;
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      seen = { href: this.href, download: this.download, inDom: document.body.contains(this) };
    });

    saveBlob(new Blob(["a"]), "x.csv");

    expect(seen).toEqual({ href: "blob:x", download: "x.csv", inDom: true });
    expect(document.querySelector("a[download]")).toBeNull();
    expect(revoke).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1000);
    expect(revoke).toHaveBeenCalledWith("blob:x");
  });
});
