"use client";

import { useCallback, useEffect, useState } from "react";

// Older Safari (iPad) only has the webkit-prefixed Fullscreen API.
type FsDocument = Document & {
  webkitFullscreenEnabled?: boolean;
  webkitFullscreenElement?: Element | null;
  webkitExitFullscreen?: () => Promise<void> | void;
};
type FsElement = HTMLElement & {
  webkitRequestFullscreen?: () => Promise<void> | void;
};

/** False on iPhone Safari and inside iframes without `allowfullscreen`. */
export function fullscreenSupported(): boolean {
  if (typeof document === "undefined") return false;
  const d = document as FsDocument;
  return Boolean(d.fullscreenEnabled || d.webkitFullscreenEnabled);
}

export function isFullscreen(): boolean {
  if (typeof document === "undefined") return false;
  const d = document as FsDocument;
  return Boolean(d.fullscreenElement || d.webkitFullscreenElement);
}

/** Must run from a tap or key press; browsers refuse it otherwise. Never throws. */
export async function enterFullscreen(): Promise<void> {
  const el = document.documentElement as FsElement;
  try {
    if (el.requestFullscreen) await el.requestFullscreen({ navigationUI: "hide" });
    else await el.webkitRequestFullscreen?.();
  } catch {
    // Refused (no user gesture, or blocked by the browser): stay as we are.
  }
}

export async function exitFullscreen(): Promise<void> {
  const d = document as FsDocument;
  try {
    if (d.exitFullscreen) await d.exitFullscreen();
    else await d.webkitExitFullscreen?.();
  } catch {
    // Already left (Esc raced the tap).
  }
}

/** Whole-page full screen (pwa.md § Full screen). SSR and first render: unsupported, off. */
export function useFullscreen(): { supported: boolean; active: boolean; toggle: () => void } {
  const [supported, setSupported] = useState(false);
  const [active, setActive] = useState(false);
  useEffect(() => {
    const update = () => setActive(isFullscreen());
    setSupported(fullscreenSupported());
    update();
    document.addEventListener("fullscreenchange", update);
    document.addEventListener("webkitfullscreenchange", update);
    return () => {
      document.removeEventListener("fullscreenchange", update);
      document.removeEventListener("webkitfullscreenchange", update);
    };
  }, []);
  const toggle = useCallback(() => {
    void (isFullscreen() ? exitFullscreen() : enterFullscreen());
  }, []);
  return { supported, active, toggle };
}
