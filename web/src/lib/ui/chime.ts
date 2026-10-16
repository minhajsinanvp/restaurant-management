/**
 * Kitchen chime synthesised with the Web Audio API — no audio files to load or cache.
 *
 * Browsers only let a page start audio after a user gesture (autoplay policy), so the
 * AudioContext is created/resumed inside `unlock()`, which callers run from the first
 * pointerdown/keydown on the page. Until then `play()` is a silent no-op and the UI
 * shows "Tap to enable sound".
 */

export type ChimeKind = "ticket" | "addon";

type AudioCtor = new () => AudioContext;

/** Per-device mute (a kitchen tablet, not a user setting). */
export const KDS_MUTE_KEY = "meelmate.kds.sound_muted";

export function readMuted(storage: Pick<Storage, "getItem"> | null = safeStorage()): boolean {
  try {
    return storage?.getItem(KDS_MUTE_KEY) === "1";
  } catch {
    return false;
  }
}

export function writeMuted(
  muted: boolean,
  storage: Pick<Storage, "setItem" | "removeItem"> | null = safeStorage(),
): void {
  try {
    if (muted) storage?.setItem(KDS_MUTE_KEY, "1");
    else storage?.removeItem(KDS_MUTE_KEY);
  } catch {
    /* private mode / quota: mute just won't persist */
  }
}

function safeStorage(): Storage | null {
  try {
    return typeof window === "undefined" ? null : window.localStorage;
  } catch {
    return null;
  }
}

function resolveCtor(): AudioCtor | undefined {
  if (typeof window === "undefined") return undefined;
  const w = window as Window & { webkitAudioContext?: AudioCtor };
  return (window.AudioContext as AudioCtor | undefined) ?? w.webkitAudioContext;
}

/** Notes per alert: a rising three-note call for a new ticket, a double beep for add-ons. */
export const CHIME_NOTES: Record<ChimeKind, { freq: number; at: number; dur: number }[]> = {
  ticket: [
    { freq: 784, at: 0, dur: 0.16 },
    { freq: 988, at: 0.17, dur: 0.16 },
    { freq: 1319, at: 0.34, dur: 0.32 },
  ],
  addon: [
    { freq: 1047, at: 0, dur: 0.12 },
    { freq: 1047, at: 0.2, dur: 0.12 },
  ],
};

export class Chime {
  private ctx: AudioContext | null = null;
  private readonly Ctor: AudioCtor | undefined;

  constructor(Ctor: AudioCtor | undefined = resolveCtor()) {
    this.Ctor = Ctor;
  }

  get supported(): boolean {
    return !!this.Ctor;
  }

  get unlocked(): boolean {
    return this.ctx?.state === "running";
  }

  /** Call from a user gesture. Resolves true once audio can play. */
  async unlock(): Promise<boolean> {
    if (!this.Ctor) return false;
    try {
      if (!this.ctx) this.ctx = new this.Ctor();
      if (this.ctx.state !== "running") await this.ctx.resume();
    } catch {
      return false;
    }
    return this.unlocked;
  }

  /** Play an alert. Returns false (silently) when audio is locked or unsupported. */
  play(kind: ChimeKind, volume = 0.5): boolean {
    const ctx = this.ctx;
    if (!ctx || ctx.state !== "running") return false;
    const start = ctx.currentTime + 0.02;
    for (const note of CHIME_NOTES[kind]) {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "triangle";
      osc.frequency.setValueAtTime(note.freq, start + note.at);
      // Short attack + exponential decay: audible over a kitchen fan, no click.
      gain.gain.setValueAtTime(0.0001, start + note.at);
      gain.gain.exponentialRampToValueAtTime(volume, start + note.at + 0.015);
      gain.gain.exponentialRampToValueAtTime(0.0001, start + note.at + note.dur);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(start + note.at);
      osc.stop(start + note.at + note.dur + 0.05);
    }
    return true;
  }

  close(): void {
    void this.ctx?.close().catch(() => undefined);
    this.ctx = null;
  }
}
