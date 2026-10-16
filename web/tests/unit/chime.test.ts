import { afterEach, describe, expect, it } from "vitest";

import { CHIME_NOTES, Chime, KDS_MUTE_KEY, readMuted, writeMuted } from "@/lib/ui/chime";

afterEach(() => localStorage.clear());

class FakeParam {
  calls: string[] = [];
  setValueAtTime() {
    this.calls.push("set");
  }
  exponentialRampToValueAtTime() {
    this.calls.push("ramp");
  }
}

class FakeNode {
  frequency = new FakeParam();
  gain = new FakeParam();
  type = "";
  connect() {}
  start() {}
  stop() {}
}

let created = 0;
class FakeAudioContext {
  state: "suspended" | "running" | "closed" = "suspended";
  currentTime = 0;
  destination = {};
  oscillators = 0;
  constructor() {
    created += 1;
  }
  async resume() {
    this.state = "running";
  }
  async close() {
    this.state = "closed";
  }
  createOscillator() {
    this.oscillators += 1;
    return new FakeNode();
  }
  createGain() {
    return new FakeNode();
  }
}

describe("KDS chime", () => {
  it("is silent until unlocked by a gesture, then plays the right notes", async () => {
    created = 0;
    const chime = new Chime(FakeAudioContext as unknown as new () => AudioContext);
    expect(chime.supported).toBe(true);
    expect(chime.play("ticket")).toBe(false); // locked: no context yet
    expect(created).toBe(0); // never created outside a gesture
    expect(await chime.unlock()).toBe(true);
    expect(chime.unlocked).toBe(true);
    expect(chime.play("ticket")).toBe(true);
    expect(chime.play("addon")).toBe(true);
    const ctx = (chime as unknown as { ctx: FakeAudioContext }).ctx;
    expect(ctx.oscillators).toBe(CHIME_NOTES.ticket.length + CHIME_NOTES.addon.length);
  });

  it("reports unsupported browsers without throwing", async () => {
    const chime = new Chime(undefined);
    expect(chime.supported).toBe(false);
    expect(await chime.unlock()).toBe(false);
    expect(chime.play("ticket")).toBe(false);
  });

  it("remembers mute per device", () => {
    expect(readMuted()).toBe(false);
    writeMuted(true);
    expect(localStorage.getItem(KDS_MUTE_KEY)).toBe("1");
    expect(readMuted()).toBe(true);
    writeMuted(false);
    expect(readMuted()).toBe(false);
  });

  it("survives storage that throws", () => {
    const broken = {
      getItem: () => {
        throw new Error("denied");
      },
      setItem: () => {
        throw new Error("denied");
      },
      removeItem: () => {
        throw new Error("denied");
      },
    };
    expect(readMuted(broken)).toBe(false);
    expect(() => writeMuted(true, broken)).not.toThrow();
  });
});
