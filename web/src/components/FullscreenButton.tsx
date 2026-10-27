"use client";

import { useFullscreen } from "@/lib/ui/useFullscreen";

/**
 * Top-bar **Full screen** / **Exit full screen** toggle for the POS and KDS (pwa.md § Full
 * screen). Renders nothing where the browser can't go full screen (iPhone Safari). `iconOnly`
 * (the POS top bar) keeps the words for screen readers and the tooltip.
 */
export function FullscreenButton({
  className = "btn btn-ghost",
  iconOnly = false,
}: {
  className?: string;
  iconOnly?: boolean;
}) {
  const { supported, active, toggle } = useFullscreen();
  if (!supported) return null;
  const label = active ? "Exit full screen" : "Full screen";
  if (iconOnly) {
    return (
      <button type="button" className={className} onClick={toggle} aria-label={label} title={label}>
        <FullscreenIcon exit={active} />
      </button>
    );
  }
  return (
    <button type="button" className={className} onClick={toggle}>
      <FullscreenIcon exit={active} /> {label}
    </button>
  );
}

function FullscreenIcon({ exit }: { exit: boolean }) {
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
      {exit ? (
        <path d="M8 3v3a2 2 0 0 1-2 2H3M21 8h-3a2 2 0 0 1-2-2V3M3 16h3a2 2 0 0 1 2 2v3M16 21v-3a2 2 0 0 1 2-2h3" />
      ) : (
        <path d="M8 3H5a2 2 0 0 0-2 2v3M21 8V5a2 2 0 0 0-2-2h-3M3 16v3a2 2 0 0 0 2 2h3M16 21h3a2 2 0 0 0 2-2v-3" />
      )}
    </svg>
  );
}
