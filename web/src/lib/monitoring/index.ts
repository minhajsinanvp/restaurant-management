/**
 * Error reporting facade (docs/v2/types/pwa.md § Monitoring).
 *
 * Off unless NEXT_PUBLIC_SENTRY_DSN is set at BUILD time. When off, nothing extra is
 * downloaded: the reporter (./sentry) is a separate chunk fetched on first use.
 */
import { BUILD_ID } from "@/lib/pwa/config";

import type { ReportContext } from "./sentry";

export type { ReportContext };

const DSN = process.env.NEXT_PUBLIC_SENTRY_DSN?.trim() || "";
const ENVIRONMENT = process.env.NEXT_PUBLIC_SENTRY_ENVIRONMENT?.trim() || "production";

export const MONITORING_ENABLED = DSN !== "";

type Reporter = typeof import("./sentry");
let loading: Promise<Reporter | null> | null = null;

function loadReporter(): Promise<Reporter | null> | null {
  if (!MONITORING_ENABLED || typeof window === "undefined") return null;
  loading ??= import("./sentry")
    .then((m) => (m.initMonitoring({ dsn: DSN, release: BUILD_ID, environment: ENVIRONMENT }) ? m : null))
    .catch(() => null);
  return loading;
}

/** Install window.onerror / unhandledrejection reporting (root layout, once). */
export function startMonitoring(): void {
  void loadReporter()?.then((m) => m?.installGlobalHandlers());
}

/** Report a caught error (error boundaries). Never throws; no-op when monitoring is off. */
export function reportError(error: unknown, context: ReportContext = {}): void {
  void loadReporter()?.then((m) => {
    m?.captureException(error, context);
  });
}
