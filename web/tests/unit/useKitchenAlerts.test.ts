import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { KitchenOrderLike } from "@/lib/ui/kitchenAlerts";
import { KDS_CHIME_GAP_MS, KDS_FLASH_MS, useKitchenAlerts } from "@/lib/ui/useKitchenAlerts";

import { mount, type Mounted } from "./renderHelpers";

let plays = 0;
class FakeAudioContext {
  state = "suspended";
  currentTime = 0;
  destination = {};
  async resume() {
    this.state = "running";
  }
  async close() {}
  createOscillator() {
    plays += 1;
    return { frequency: { setValueAtTime() {} }, type: "", connect() {}, start() {}, stop() {} };
  }
  createGain() {
    return { gain: { setValueAtTime() {}, exponentialRampToValueAtTime() {} }, connect() {} };
  }
}

type Api = ReturnType<typeof useKitchenAlerts>;
let api: Api;
function Harness() {
  api = useKitchenAlerts();
  return null;
}

let mounted: Mounted | null = null;
beforeEach(() => {
  plays = 0;
  vi.stubGlobal("AudioContext", FakeAudioContext);
  vi.useFakeTimers();
  localStorage.clear();
});
afterEach(() => {
  mounted?.unmount();
  mounted = null;
  vi.useRealTimers();
});

const o = (id: string, lines: [string, string][]): KitchenOrderLike => ({
  id,
  lines: lines.map(([lid, status]) => ({ id: lid, status })),
});

async function gesture() {
  await act(async () => {
    window.dispatchEvent(new Event("pointerdown"));
    await Promise.resolve();
    await Promise.resolve();
  });
}

describe("useKitchenAlerts", () => {
  it("seeds silently, then chimes + flashes new tickets; flash expires", async () => {
    mounted = mount(Harness, {});
    await gesture();
    expect(api.soundReady).toBe(true);
    act(() => api.process([o("o1", [["a", "preparing"]])], () => "ORD-1"));
    expect(plays).toBe(0);
    expect(api.isFlashing("o1")).toBe(false);

    act(() => api.process([o("o1", [["a", "preparing"]]), o("o2", [["b", "preparing"]])], () => "ORD-2"));
    expect(plays).toBeGreaterThan(0);
    expect(api.isFlashing("o2")).toBe(true);
    expect(api.announcement).toContain("New ticket ORD-2");

    await act(async () => {
      await vi.advanceTimersByTimeAsync(KDS_FLASH_MS + 100);
    });
    expect(api.isFlashing("o2")).toBe(false);
  });

  it("rate-limits chimes and respects mute (persisted)", async () => {
    mounted = mount(Harness, {});
    await gesture();
    act(() => api.process([], () => ""));
    act(() => api.process([o("o1", [["a", "preparing"]])], () => "A"));
    const afterFirst = plays;
    expect(afterFirst).toBeGreaterThan(0);
    act(() => api.process([o("o1", [["a", "preparing"]]), o("o2", [["b", "preparing"]])], () => "B"));
    expect(plays).toBe(afterFirst); // inside the gap: flash only
    expect(api.isFlashing("o2")).toBe(true);

    act(() => api.toggleMute());
    expect(api.muted).toBe(true);
    expect(localStorage.getItem("meelmate.kds.sound_muted")).toBe("1");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(KDS_CHIME_GAP_MS + 10);
    });
    act(() =>
      api.process(
        [o("o1", [["a", "preparing"]]), o("o2", [["b", "preparing"]]), o("o3", [["c", "preparing"]])],
        () => "C",
      ),
    );
    expect(plays).toBe(afterFirst); // muted
    expect(api.isFlashing("o3")).toBe(true); // still flashes
  });
});
