"use client";

import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { isShellPath, serviceWorkerUrl, swMode, warmableResourceUrls } from "./config";

import "./pwa.css";

/** If `controllerchange` never fires after "Reload", reload anyway. */
const RELOAD_FALLBACK_MS = 3000;
/** Let the screen settle before asking the worker to keep a copy of it. */
const CACHE_PAGE_DELAY_MS = 1500;

function swSupported(): boolean {
  return typeof navigator !== "undefined" && "serviceWorker" in navigator;
}

/**
 * Registers /sw.js (production only) from the POS and KDS layouts, keeps visited
 * screens available offline, and shows "Update available" when a new deploy's
 * worker is waiting. See docs/v2/types/pwa.md.
 */
export function ServiceWorkerRegistrar() {
  const [waiting, setWaiting] = useState<ServiceWorker | null>(null);
  const [dismissed, setDismissed] = useState(false);
  const reloadRequested = useRef(false);
  const pathname = usePathname();

  useEffect(() => {
    const mode = swMode();
    if (mode === "off" || !swSupported()) return;
    const sw = navigator.serviceWorker;
    if (mode === "unregister") {
      void sw
        .getRegistrations()
        .then((regs) => Promise.all(regs.map((r) => r.unregister())))
        .catch(() => {});
      return;
    }

    let cancelled = false;
    let registration: ServiceWorkerRegistration | null = null;

    const offerIfWaiting = (worker: ServiceWorker | null) => {
      // No controller = first install: nothing to update, the worker just takes over.
      if (!cancelled && worker && worker.state === "installed" && sw.controller) {
        setWaiting(worker);
        setDismissed(false);
      }
    };
    const track = (worker: ServiceWorker | null) => {
      if (!worker) return;
      offerIfWaiting(worker);
      worker.addEventListener("statechange", () => offerIfWaiting(worker));
    };
    const onControllerChange = () => {
      if (reloadRequested.current) window.location.reload();
    };
    const onVisible = () => {
      if (document.visibilityState === "visible") void registration?.update().catch(() => {});
    };

    sw.addEventListener("controllerchange", onControllerChange);
    document.addEventListener("visibilitychange", onVisible);

    sw.register(serviceWorkerUrl(), { scope: "/", updateViaCache: "none" })
      .then((reg) => {
        registration = reg;
        offerIfWaiting(reg.waiting);
        track(reg.installing);
        reg.addEventListener("updatefound", () => track(reg.installing));
      })
      .catch(() => {
        /* Blocked or unsupported: the app still works online. */
      });

    // This page loaded before the worker controlled it: hand over what it fetched.
    void sw.ready
      .then((reg) => {
        if (cancelled) return;
        const names = performance.getEntriesByType("resource").map((e) => e.name);
        const urls = warmableResourceUrls(names, window.location.origin);
        reg.active?.postMessage({ type: "CACHE_URLS", urls });
      })
      .catch(() => {});

    return () => {
      cancelled = true;
      sw.removeEventListener("controllerchange", onControllerChange);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, []);

  // Keep each visited POS / KDS screen (e.g. a ticket) available for an offline reload.
  useEffect(() => {
    if (swMode() !== "register" || !swSupported() || !isShellPath(pathname)) return;
    let cancelled = false;
    const timer = window.setTimeout(() => {
      const url = window.location.pathname + window.location.search;
      void navigator.serviceWorker.ready
        .then((reg) => {
          if (!cancelled) reg.active?.postMessage({ type: "CACHE_PAGE", url });
        })
        .catch(() => {});
    }, CACHE_PAGE_DELAY_MS);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [pathname]);

  if (!waiting || dismissed) return null;

  function applyUpdate() {
    if (!waiting) return;
    reloadRequested.current = true;
    waiting.postMessage({ type: "SKIP_WAITING" });
    window.setTimeout(() => window.location.reload(), RELOAD_FALLBACK_MS);
  }

  return (
    <div className="mm-update-toast" role="status" aria-live="polite">
      <p className="mm-update-toast__text">
        <strong>Update available.</strong> Reload to use the latest MeelMate.
      </p>
      <div className="mm-update-toast__actions">
        <button type="button" className="mm-update-toast__reload" onClick={applyUpdate}>
          Reload
        </button>
        <button type="button" className="mm-update-toast__later" onClick={() => setDismissed(true)}>
          Later
        </button>
      </div>
    </div>
  );
}
