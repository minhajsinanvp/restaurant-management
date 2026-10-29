// Late kitchen tickets (docs/v2/types/service-speed.md § 4).
import { describe, expect, it } from "vitest";

import { kitchenAgeText, ticketTiming } from "@/lib/kds/timing";
import type { OrderLine } from "@/lib/kds/types";

const T0 = Date.parse("2026-10-29T19:15:00+05:30");
const min = (m: number) => T0 + m * 60_000;
const SENT = new Date(T0).toISOString();

function line(id: string, over: Partial<OrderLine> = {}): OrderLine {
  return { id, name_snapshot: id, quantity: "1", status: "preparing", kitchen_note: "", sent_at: SENT, ...over };
}

describe("ticketTiming", () => {
  it("ok until the slowest waiting dish's normal time, due after, late 5 min later", () => {
    const lines = [line("tea", { normal_minutes: 3 }), line("biryani", { normal_minutes: 15 })];
    expect(ticketTiming(lines, min(10))).toEqual({ ageMin: 10, state: "ok", overMin: 0 });
    expect(ticketTiming(lines, min(17))).toEqual({ ageMin: 17, state: "due", overMin: 2 });
    expect(ticketTiming(lines, min(22))).toEqual({ ageMin: 22, state: "late", overMin: 7 });
  });

  it("a ready line stops counting; when only fast lines wait, the card follows them", () => {
    const lines = [line("biryani", { normal_minutes: 15, status: "ready" }), line("porotta", { normal_minutes: 4 })];
    expect(ticketTiming(lines, min(12)).state).toBe("late");
    const allReady = lines.map((l) => ({ ...l, status: "ready" }));
    expect(ticketTiming(allReady, min(30))).toEqual({ ageMin: null, state: "ok", overMin: 0 });
  });

  it("cooking time off / no normal never makes a card late, but the age still shows", () => {
    const lines = [line("water", { normal_minutes: null }), line("vada")];
    expect(ticketTiming(lines, min(45))).toEqual({ ageMin: 45, state: "ok", overMin: 0 });
  });

  it("each send has its own clock; lines not sent yet are ignored", () => {
    const later = new Date(min(20)).toISOString();
    const lines = [
      line("biryani", { normal_minutes: 15, status: "ready" }),
      line("lime soda", { normal_minutes: 3, sent_at: later }),
      line("dessert", { status: "pending", sent_at: null, normal_minutes: 2 }),
    ];
    // The second send went at 20 min: at 22 min it is fine, at 24 min due, at 29 min late.
    expect(ticketTiming(lines, min(22))).toEqual({ ageMin: 2, state: "ok", overMin: 0 });
    expect(ticketTiming(lines, min(24)).state).toBe("due");
    expect(ticketTiming(lines, min(29)).state).toBe("late");
  });

  it("an older API without sent_at shows nothing", () => {
    expect(ticketTiming([line("x", { sent_at: undefined, normal_minutes: 5 })], min(60))).toEqual({
      ageMin: null,
      state: "ok",
      overMin: 0,
    });
  });
});

describe("kitchenAgeText", () => {
  it("minutes, then hours", () => {
    expect(kitchenAgeText(12)).toBe("12 min");
    expect(kitchenAgeText(65)).toBe("1 h 5 min");
  });
});
