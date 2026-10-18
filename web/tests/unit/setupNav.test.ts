import { describe, expect, it } from "vitest";

import { isSetupFinished, SETUP_HREF, withoutSetupLink } from "@/lib/admin/setupNav";

const groups = [
  {
    label: "Overview",
    links: [
      { label: "Dashboard", href: "/admin/dashboard" },
      { label: "Setup", href: SETUP_HREF },
    ],
  },
  { label: "Menu", links: [{ label: "Menu management", href: "/admin/menu" }] },
];

describe("setup nav", () => {
  it("is finished once every required step is done or the owner skipped it", () => {
    expect(isSetupFinished({ all_required_done: true, dismissed: false })).toBe(true);
    expect(isSetupFinished({ all_required_done: false, dismissed: true })).toBe(true);
    expect(isSetupFinished({ all_required_done: false, dismissed: false })).toBe(false);
  });

  it("drops only the Setup link", () => {
    const nav = withoutSetupLink(groups);
    expect(nav.map((g) => g.links.map((l) => l.label))).toEqual([
      ["Dashboard"],
      ["Menu management"],
    ]);
    // The input is not mutated.
    expect(groups[0].links).toHaveLength(2);
  });

  it("drops a group the Setup link leaves empty", () => {
    const nav = withoutSetupLink([
      { label: "Only setup", links: [{ href: SETUP_HREF }] },
      ...groups.slice(1),
    ]);
    expect(nav.map((g) => g.label)).toEqual(["Menu"]);
  });
});
