/**
 * Minimal Sentry reporter for the browser (docs/v2/types/pwa.md § Monitoring).
 *
 * Why not @sentry/nextjs / @sentry/browser: we only need "send an error event", and
 * the SDK costs ~30 KB gzipped on every POS screen (more with the Next wrapper, which
 * also rewrites next.config and adds build plugins). This file is ~3 KB, loaded only
 * when NEXT_PUBLIC_SENTRY_DSN is set at build time (lib/monitoring/index.ts).
 *
 * Privacy: no user object, no breadcrumbs, no request headers, no cookies. URLs lose
 * their query and fragment (the handoff code lives in `#mmcode=`). Messages and stack
 * frames are scrubbed of tokens, auth headers, PINs, passwords, emails and phone numbers.
 */

import { ApiError } from "@/lib/apiCore";

export type SentryDsn = {
  publicKey: string;
  origin: string;
  projectId: string;
  envelopeUrl: string;
  raw: string;
};

export type ReportContext = {
  surface?: string;
  /** Next.js server error digest (error.tsx `error.digest`). */
  digest?: string;
  /** Unhandled (window.onerror / unhandledrejection) vs caught by an error boundary. */
  handled?: boolean;
  tags?: Record<string, string | number | null | undefined>;
};

export type MonitoringConfig = {
  dsn: string;
  release?: string;
  environment?: string;
  /** Test seam; defaults to fetch(keepalive). */
  transport?: (url: string, body: string) => void;
  /** Test seam; defaults to window.location.href. */
  pageUrl?: () => string;
};

type StackFrame = { filename: string; function: string; lineno?: number; colno?: number; in_app: boolean };

const SDK = { name: "meelmate.web", version: "1.0.0" } as const;
const MAX_EVENTS_PER_PAGE = 20;
const MAX_MESSAGE = 1000;
const MAX_FRAMES = 50;
const FILTERED = "[Filtered]";

/** Parse `https://<key>@<host>[/<path>]/<project>`. Returns null for anything else. */
export function parseDsn(dsn: string | undefined | null): SentryDsn | null {
  if (!dsn) return null;
  let url: URL;
  try {
    url = new URL(dsn.trim());
  } catch {
    return null;
  }
  if (url.protocol !== "https:" && url.protocol !== "http:") return null;
  const publicKey = decodeURIComponent(url.username);
  const parts = url.pathname.split("/").filter(Boolean);
  const projectId = parts.pop();
  if (!publicKey || !projectId || !/^\d+$/.test(projectId)) return null;
  const prefix = parts.length ? `/${parts.join("/")}` : "";
  const query = new URLSearchParams({
    sentry_key: publicKey,
    sentry_version: "7",
    sentry_client: `${SDK.name}/${SDK.version}`,
  });
  return {
    publicKey,
    origin: url.origin,
    projectId,
    envelopeUrl: `${url.origin}${prefix}/api/${projectId}/envelope/?${query.toString()}`,
    raw: `${url.protocol}//${url.username}@${url.host}${url.pathname}`,
  };
}

const SCRUBBERS: ReadonlyArray<readonly [RegExp, string]> = [
  // Authorization header values: "Token abc…", "Bearer abc…".
  [/\b(Token|Bearer|Basic)\s+[A-Za-z0-9._~+/=-]{6,}/gi, `$1 ${FILTERED}`],
  // key=value / "key": "value" for secret-ish keys (PINs, passwords, tokens, handoff codes).
  [
    /(\b(?:authorization|x-manager-approval|cookie|set-cookie|pin|manager_pin|password|passcode|secret|token|access_token|refresh_token|otp|mmcode|mmhandoff|binding|approval_token)["']?\s*[:=]\s*["']?)[^"'&\s,;}]+/gi,
    `$1${FILTERED}`,
  ],
  [/[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g, "[email]"],
  // Indian mobile numbers (optionally +91 / 0 prefixed).
  // (No lookbehind: Safari < 16.4 can't parse it.)
  [/(^|[^\w-])(?:\+?91[\s-]?|0)?[6-9]\d{9}(?!\d)/g, "$1[phone]"],
  // Long hex / base64-ish secrets (DRF tokens are 40 hex chars). UUIDs keep their hyphens, so survive.
  [/\b[A-Fa-f0-9]{32,}\b/g, FILTERED],
  [/\b[A-Za-z0-9_-]{48,}\b/g, FILTERED],
];

export function scrubString(input: string): string {
  let out = input;
  for (const [re, replacement] of SCRUBBERS) out = out.replace(re, replacement);
  return out;
}

/** Drop query string and fragment; keep origin + path (UUIDs in paths are not PII). */
export function scrubUrl(input: string): string {
  try {
    const url = new URL(input);
    return scrubString(`${url.origin}${url.pathname}`);
  } catch {
    return scrubString(input.split(/[?#]/)[0] ?? "");
  }
}

const CHROME_FRAME = /^\s*at (?:(.+?) \()?(.+?):(\d+):(\d+)\)?\s*$/;
const GECKO_FRAME = /^\s*(.*?)@(.+?):(\d+):(\d+)\s*$/;

/** Chrome / Firefox / Safari stack text → Sentry frames (oldest call first). */
export function parseStack(stack: string | undefined): StackFrame[] {
  if (!stack) return [];
  const frames: StackFrame[] = [];
  for (const line of stack.split("\n")) {
    const m = CHROME_FRAME.exec(line) || GECKO_FRAME.exec(line);
    if (!m) continue;
    const filename = scrubUrl(m[2]);
    frames.push({
      filename,
      function: m[1] ? scrubString(m[1]).slice(0, 200) : "?",
      lineno: Number(m[3]),
      colno: Number(m[4]),
      in_app: !/^(chrome|moz|safari|webkit)-extension:/.test(m[2]),
    });
  }
  return frames.slice(0, MAX_FRAMES).reverse();
}

function errorParts(error: unknown): { type: string; value: string; stack?: string } {
  if (error instanceof Error) {
    return { type: error.name || "Error", value: error.message || "", stack: error.stack };
  }
  if (typeof error === "string") return { type: "Error", value: error };
  try {
    return { type: "NonError", value: JSON.stringify(error)?.slice(0, MAX_MESSAGE) ?? String(error) };
  } catch {
    return { type: "NonError", value: String(error) };
  }
}

/**
 * Expected failures that are not bugs: offline / unreachable API, auth, permission,
 * validation, throttling. 5xx and unexpected responses are still reported.
 */
export function shouldIgnore(error: unknown): boolean {
  if (error instanceof ApiError) {
    if (error.status === 0) return true; // offline / API unreachable
    if (error.code === "bad_response") return false; // proxy error page, HTML instead of JSON
    return error.status < 500;
  }
  const { type, value } = errorParts(error);
  if (type === "AbortError") return true;
  if (type === "TypeError" && /^(failed to fetch|load failed|networkerror when attempting to fetch resource\.?)$/i.test(value)) {
    return true;
  }
  return /ResizeObserver loop|Non-Error promise rejection captured/i.test(value);
}

function surfaceFromUrl(url: string): string {
  try {
    const first = new URL(url).pathname.split("/")[1] || "hub";
    return ["pos", "kds", "admin", "superadmin"].includes(first) ? first : "hub";
  } catch {
    return "unknown";
  }
}

function randomEventId(): string {
  const c = globalThis.crypto;
  if (c?.randomUUID) return c.randomUUID().replace(/-/g, "");
  let id = "";
  for (let i = 0; i < 32; i += 1) id += Math.floor(Math.random() * 16).toString(16);
  return id;
}

export type SentryEvent = {
  event_id: string;
  timestamp: number;
  platform: "javascript";
  level: "error";
  logger: string;
  release?: string;
  environment?: string;
  request: { url: string };
  tags: Record<string, string>;
  extra: Record<string, string>;
  exception: {
    values: Array<{
      type: string;
      value: string;
      stacktrace?: { frames: StackFrame[] };
      mechanism: { type: string; handled: boolean };
    }>;
  };
  sdk: { name: string; version: string; settings: { infer_ip: "never" } };
};

export function buildEvent(
  error: unknown,
  context: ReportContext,
  config: Pick<MonitoringConfig, "release" | "environment">,
  pageUrl: string,
): SentryEvent {
  const parts = errorParts(error);
  const frames = parseStack(parts.stack);
  const tags: Record<string, string> = { surface: context.surface || surfaceFromUrl(pageUrl) };
  if (error instanceof ApiError) {
    tags.http_status = String(error.status);
    tags.error_code = error.code;
    if (error.requestId) tags.request_id = error.requestId;
  }
  for (const [k, v] of Object.entries(context.tags || {})) {
    if (v !== null && v !== undefined && v !== "") tags[k] = scrubString(String(v)).slice(0, 200);
  }
  const extra: Record<string, string> = {};
  if (context.digest) extra.digest = context.digest;
  const handled = context.handled ?? true;
  return {
    event_id: randomEventId(),
    timestamp: Date.now() / 1000,
    platform: "javascript",
    level: "error",
    logger: "meelmate.web",
    release: config.release,
    environment: config.environment,
    request: { url: scrubUrl(pageUrl) },
    tags,
    extra,
    exception: {
      values: [
        {
          type: scrubString(parts.type).slice(0, 200),
          value: scrubString(parts.value).slice(0, MAX_MESSAGE),
          ...(frames.length ? { stacktrace: { frames } } : {}),
          mechanism: { type: handled ? "generic" : "onerror", handled },
        },
      ],
    },
    sdk: { ...SDK, settings: { infer_ip: "never" } },
  };
}

export function buildEnvelope(event: SentryEvent, dsn: SentryDsn): string {
  const header = { event_id: event.event_id, sent_at: new Date().toISOString(), dsn: dsn.raw, sdk: SDK };
  return `${JSON.stringify(header)}\n${JSON.stringify({ type: "event" })}\n${JSON.stringify(event)}\n`;
}

function defaultTransport(url: string, body: string): void {
  void fetch(url, {
    method: "POST",
    body,
    keepalive: body.length < 60_000,
    credentials: "omit",
    // text/plain keeps this a CORS "simple request" (no preflight); Sentry accepts it.
    headers: { "Content-Type": "text/plain;charset=UTF-8" },
  }).catch(() => {});
}

function lastFrame(frames: StackFrame[] | undefined): string {
  return frames && frames.length ? frames[frames.length - 1].filename : "";
}

type State = {
  dsn: SentryDsn;
  config: MonitoringConfig;
  sent: number;
  seen: Set<string>;
  handlersInstalled: boolean;
};

let state: State | null = null;

/** Configure the reporter. Returns false (and stays off) for a missing / invalid DSN. */
export function initMonitoring(config: MonitoringConfig): boolean {
  const dsn = parseDsn(config.dsn);
  if (!dsn) {
    state = null;
    return false;
  }
  state = { dsn, config, sent: 0, seen: new Set(), handlersInstalled: false };
  return true;
}

/** Report an error. Never throws; no-op when monitoring is off. Returns the event id if sent. */
export function captureException(error: unknown, context: ReportContext = {}): string | null {
  try {
    if (!state || shouldIgnore(error)) return null;
    if (state.sent >= MAX_EVENTS_PER_PAGE) return null;
    const pageUrl = state.config.pageUrl?.() ?? (typeof window !== "undefined" ? window.location.href : "");
    const event = buildEvent(error, context, state.config, pageUrl);
    const first = event.exception.values[0];
    const key = `${first.type}:${first.value}:${lastFrame(first.stacktrace?.frames)}`;
    if (state.seen.has(key)) return null;
    state.seen.add(key);
    state.sent += 1;
    (state.config.transport ?? defaultTransport)(state.dsn.envelopeUrl, buildEnvelope(event, state.dsn));
    return event.event_id;
  } catch {
    return null;
  }
}

/** window.onerror + unhandledrejection → captureException(handled: false). Idempotent. */
export function installGlobalHandlers(): void {
  if (!state || state.handlersInstalled || typeof window === "undefined") return;
  state.handlersInstalled = true;
  window.addEventListener("error", (e: ErrorEvent) => {
    captureException(e.error ?? e.message, { handled: false });
  });
  window.addEventListener("unhandledrejection", (e: PromiseRejectionEvent) => {
    captureException(e.reason, { handled: false });
  });
}

/** Test helper. */
export function resetMonitoringForTests(): void {
  state = null;
}
