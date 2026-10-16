import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { pollDelay, usePolling, type PollingOptions } from "@/lib/ui/usePolling";

import { mount, type Mounted } from "./renderHelpers";

let visibility: DocumentVisibilityState = "visible";
let mounted: Mounted | null = null;

beforeEach(() => {
  vi.useFakeTimers();
  visibility = "visible";
  Object.defineProperty(document, "visibilityState", { configurable: true, get: () => visibility });
});

afterEach(() => {
  mounted?.unmount();
  mounted = null;
  vi.useRealTimers();
});

function setVisibility(v: DocumentVisibilityState) {
  visibility = v;
  act(() => {
    document.dispatchEvent(new Event("visibilitychange"));
  });
}

async function advance(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

function Harness({ run, opts }: { run: () => void; opts: PollingOptions }) {
  usePolling(run, opts);
  return null;
}

describe("pollDelay", () => {
  it("pauses when hidden unless a hidden interval is given", () => {
    expect(pollDelay(false, 4000)).toBe(4000);
    expect(pollDelay(true, 4000)).toBeNull();
    expect(pollDelay(true, 4000, 15000)).toBe(15000);
  });
});

describe("usePolling", () => {
  it("polls while visible, pauses when hidden, refreshes at once when visible again", async () => {
    const run = vi.fn();
    mounted = mount(Harness, { run, opts: { intervalMs: 1000 } });
    await advance(0);
    expect(run).toHaveBeenCalledTimes(1); // immediate
    await advance(1000);
    expect(run).toHaveBeenCalledTimes(2);

    setVisibility("hidden");
    await advance(10_000);
    expect(run).toHaveBeenCalledTimes(2); // paused

    setVisibility("visible");
    await advance(0);
    expect(run).toHaveBeenCalledTimes(3); // immediate refresh on return
    await advance(1000);
    expect(run).toHaveBeenCalledTimes(4);
  });

  it("still loads once when mounted in a hidden tab, then waits for it to be visible", async () => {
    visibility = "hidden";
    const run = vi.fn();
    mounted = mount(Harness, { run, opts: { intervalMs: 1000 } });
    await advance(10_000);
    expect(run).toHaveBeenCalledTimes(1);
    setVisibility("visible");
    await advance(0);
    expect(run).toHaveBeenCalledTimes(2);
  });

  it("slows down instead of pausing when hiddenIntervalMs is set (KDS)", async () => {
    const run = vi.fn();
    mounted = mount(Harness, { run, opts: { intervalMs: 1000, hiddenIntervalMs: 5000 } });
    await advance(0);
    setVisibility("hidden");
    run.mockClear();
    await advance(4999);
    expect(run).toHaveBeenCalledTimes(0);
    await advance(1);
    expect(run).toHaveBeenCalledTimes(1);
  });

  it("never overlaps a slow poll and does nothing when disabled", async () => {
    let resolve: () => void = () => {};
    const run = vi.fn(() => new Promise<void>((r) => (resolve = r)));
    mounted = mount(Harness, { run, opts: { intervalMs: 100 } });
    await advance(1000);
    expect(run).toHaveBeenCalledTimes(1); // still in flight
    resolve();
    await advance(100);
    expect(run).toHaveBeenCalledTimes(2);
    mounted.unmount();

    const idle = vi.fn();
    mounted = mount(Harness, { run: idle, opts: { intervalMs: 100, enabled: false } });
    await advance(1000);
    expect(idle).not.toHaveBeenCalled();
  });
});
