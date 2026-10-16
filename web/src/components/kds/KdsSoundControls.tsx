"use client";

/**
 * KDS sound toggle. Browsers block audio until the first tap, so while sound is on but
 * still locked we show "Tap to enable sound" (any tap on the page also unlocks it).
 */
export function KdsSoundControls({
  muted,
  supported,
  soundReady,
  onToggleMute,
  onTestSound,
}: {
  muted: boolean;
  supported: boolean;
  soundReady: boolean;
  onToggleMute: () => void;
  onTestSound: () => void;
}) {
  if (!supported) {
    return <span className="muted kds-sound-note">No sound on this browser</span>;
  }
  return (
    <>
      {!muted && !soundReady ? (
        <button type="button" className="btn btn-sound-unlock" onClick={onTestSound}>
          Tap to enable sound
        </button>
      ) : null}
      <button
        type="button"
        className={`btn-ghost btn kds-mute${muted ? " is-muted" : ""}`}
        role="switch"
        aria-checked={!muted}
        onClick={onToggleMute}
        title={muted ? "Sound is off on this device" : "Chime for new tickets and add-ons"}
      >
        <BellIcon off={muted} /> Sound <span aria-hidden="true">{muted ? "off" : "on"}</span>
      </button>
      {!muted && soundReady ? (
        <button type="button" className="btn-ghost btn" onClick={onTestSound}>
          Test
        </button>
      ) : null}
    </>
  );
}

function BellIcon({ off }: { off: boolean }) {
  return (
    <svg
      width="18"
      height="18"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      <path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9" />
      <path d="M13.73 21a2 2 0 0 1-3.46 0" />
      {off ? <line x1="2" y1="2" x2="22" y2="22" /> : null}
    </svg>
  );
}
