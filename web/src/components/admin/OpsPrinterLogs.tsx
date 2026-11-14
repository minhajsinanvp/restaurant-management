"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminDrawer } from "@/components/admin/AdminDrawer";
import { AdminIcon } from "@/components/admin/AdminIcon";
import { api, ApiError } from "@/lib/admin/api";
import {
  LOG_POLL_MS,
  LOG_WAIT_MS,
  downloadPrintLog,
  formatLogSize,
  logAskState,
  printLogFileName,
  printLogReasonLabel,
  type LogAskState,
  type OpsAgentLogFields,
  type OpsAgentLogRow,
  type OpsAgentLogText,
} from "@/lib/admin/opsPrintLogs";
import { opsApi } from "@/lib/admin/opsShops";
import { formatDateTime } from "@/lib/datetime";
import { usePolling } from "@/lib/ui/usePolling";

/** Error text with the request Ref so support can trace it. */
function errorWithRef(err: unknown, fallback: string): string {
  if (!(err instanceof ApiError)) return fallback;
  return err.requestId ? `${err.message} (Ref: ${err.requestId})` : err.message;
}

type ShopRef = { id: string; slug: string; timezone?: string };

function logTime(iso: string, timeZone?: string): string {
  return formatDateTime(iso, "—", timeZone ? { timeZone } : undefined);
}

/**
 * The shop's print agents with their log fields (`GET /ops/tenants/<id>/print-agents/`),
 * Get log (`POST …/log-request/`) and the 5 s poll while an ask is waiting (≤ 2 min).
 */
export function usePrintAgentLogs(shopId: string, onAnnounce: (text: string) => void) {
  const [agents, setAgents] = useState<Record<string, OpsAgentLogFields>>({});
  const [waitUntil, setWaitUntil] = useState<Record<string, number>>({});
  const [asking, setAsking] = useState<string | null>(null);
  const [askError, setAskError] = useState<Record<string, string>>({});
  /** Bumped per agent when a new log arrives, so an open Logs list reloads. */
  const [logsVersion, setLogsVersion] = useState<Record<string, number>>({});
  const [now, setNow] = useState(() => Date.now());
  const agentsRef = useRef(agents);
  agentsRef.current = agents;
  const announceRef = useRef(onAnnounce);
  announceRef.current = onAnnounce;

  const loadAgents = useCallback(async () => {
    try {
      const rows = await api<OpsAgentLogFields[]>(`/ops/tenants/${shopId}/print-agents/`, opsApi);
      const prev = agentsRef.current;
      const next: Record<string, OpsAgentLogFields> = {};
      const arrived: OpsAgentLogFields[] = [];
      for (const row of rows) {
        next[row.id] = row;
        const before = prev[row.id];
        if (before && (before.last_log?.id || "") !== (row.last_log?.id || "") && row.last_log) {
          arrived.push(row);
        }
      }
      setAgents(next);
      setNow(Date.now());
      if (arrived.length) {
        setLogsVersion((v) => {
          const out = { ...v };
          for (const row of arrived) out[row.id] = (out[row.id] || 0) + 1;
          return out;
        });
        announceRef.current(
          arrived.map((r) => `New log from ${r.agent_id}: ${printLogReasonLabel(r.last_log?.reason)}.`).join(" "),
        );
      }
      setWaitUntil((w) => {
        // The log came (ask cleared): stop waiting for that printer.
        const done = Object.keys(w).filter((id) => next[id] && !next[id].log_requested_at);
        if (!done.length) return w;
        const out = { ...w };
        for (const id of done) delete out[id];
        return out;
      });
    } catch {
      // The printer map shows its own load error; logs just stay as they were.
    }
  }, [shopId]);

  const waiting = Object.values(agents).some(
    (a) => logAskState(a.log_requested_at, waitUntil[a.id], now) === "waiting",
  );
  usePolling(loadAgents, { intervalMs: LOG_POLL_MS, enabled: waiting, immediate: false });

  // Re-render when the earliest wait window ends, so the button stops saying "waiting".
  useEffect(() => {
    const ends = Object.values(agents)
      .map((a) => {
        const fromAsk = a.log_requested_at ? Date.parse(a.log_requested_at) + LOG_WAIT_MS : 0;
        return Math.max(waitUntil[a.id] || 0, Number.isFinite(fromAsk) ? fromAsk : 0);
      })
      .filter((t) => t > now);
    if (!ends.length) return;
    const timer = window.setTimeout(() => setNow(Date.now()), Math.min(...ends) - now + 50);
    return () => window.clearTimeout(timer);
  }, [agents, waitUntil, now]);

  const askLog = useCallback(
    async (agentPk: string, agentId: string) => {
      setAsking(agentPk);
      setAskError((e) => ({ ...e, [agentPk]: "" }));
      try {
        const row = await api<OpsAgentLogFields>(
          `/ops/tenants/${shopId}/print-agents/${agentPk}/log-request/`,
          { method: "POST", ...opsApi },
        );
        const askedAt = Date.now();
        setAgents((a) => ({
          ...a,
          [agentPk]: {
            ...a[agentPk],
            ...row,
            log_requested_at: row.log_requested_at || new Date(askedAt).toISOString(),
          },
        }));
        setWaitUntil((w) => ({ ...w, [agentPk]: askedAt + LOG_WAIT_MS }));
        setNow(askedAt);
        announceRef.current(`Asked ${agentId} for its log. Waiting for the app.`);
      } catch (err) {
        setAskError((e) => ({ ...e, [agentPk]: errorWithRef(err, "Could not ask for the log") }));
      } finally {
        setAsking(null);
      }
    },
    [shopId],
  );

  const askState = (agentPk: string): LogAskState =>
    logAskState(agents[agentPk]?.log_requested_at, waitUntil[agentPk], now);

  return { agents, loadAgents, askLog, asking, askError, askState, logsVersion };
}

type PanelProps = {
  shop: ShopRef;
  agentPk: string;
  agentId: string;
  info: OpsAgentLogFields | undefined;
  askState: LogAskState;
  asking: boolean;
  askError: string;
  version: number;
  onAsk: () => void;
  onView: (log: OpsAgentLogRow) => void;
  onDownload: (log: OpsAgentLogRow) => Promise<string | null>;
};

/** Printer card footer: Get log, waiting note, last log line and the Logs list. */
export function PrinterLogPanel({
  shop,
  agentPk,
  agentId,
  info,
  askState,
  asking,
  askError,
  version,
  onAsk,
  onView,
  onDownload,
}: PanelProps) {
  const listId = `pm-${agentPk}-logs`;
  const [open, setOpen] = useState(false);
  const [logs, setLogs] = useState<OpsAgentLogRow[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const [downloading, setDownloading] = useState<string | null>(null);
  const lastLogId = info?.last_log?.id || "";

  const loadLogs = useCallback(async () => {
    setLoading(true);
    try {
      const rows = await api<OpsAgentLogRow[]>(
        `/ops/tenants/${shop.id}/print-agents/${agentPk}/logs/`,
        opsApi,
      );
      setLogs(rows);
      setError(null);
    } catch (err) {
      setError(errorWithRef(err, "Could not load the logs"));
    } finally {
      setLoading(false);
    }
  }, [shop.id, agentPk]);

  useEffect(() => {
    if (open) void loadLogs();
  }, [open, loadLogs, version, lastLogId]);

  async function download(log: OpsAgentLogRow) {
    setDownloading(log.id);
    setDownloadError(await onDownload(log));
    setDownloading(null);
  }

  const failed = info?.failed_30m || 0;
  const last = info?.last_log;
  const askedAt = info?.log_requested_at;

  return (
    <div className="printer-log">
      {failed > 0 ? (
        <span className="ops-printer-trouble printer-map-meta">
          <AdminIcon name="warning" /> {failed} failed in the last 30 min on this printer
        </span>
      ) : null}
      {last ? (
        <span className="muted printer-map-meta">
          Last log {logTime(last.created_at, shop.timezone)} · {printLogReasonLabel(last.reason)}
        </span>
      ) : null}
      <div className="printer-log-actions">
        <AdminAction
          type="button"
          className="btn btn-secondary"
          icon={askState === "waiting" ? "refresh" : "download"}
          showLabel
          label={
            asking
              ? "Asking…"
              : askState === "waiting"
                ? "Asked · waiting for the app…"
                : askState === "asked"
                  ? "Ask again"
                  : "Get log"
          }
          aria-describedby={askState === "idle" ? undefined : `${listId}-wait`}
          disabled={asking || askState === "waiting"}
          onClick={onAsk}
        />
        <AdminAction
          type="button"
          className="btn btn-ghost"
          icon={open ? "close" : "history"}
          showLabel
          label={open ? "Hide logs" : "Logs"}
          aria-expanded={open}
          aria-controls={listId}
          onClick={() => setOpen((o) => !o)}
        />
      </div>
      {askState === "asked" && askedAt ? (
        <span id={`${listId}-wait`}className="printer-log-wait">
          Asked {logTime(askedAt, shop.timezone)}. The app sends it when it is next running.
        </span>
      ) : askState === "waiting" ? (
        <span id={`${listId}-wait`}className="printer-log-wait">
          The app sends it within a minute if it is running.</span>
      ) : null}
      {askError ? (
        <span className="error" role="alert">
          {askError}
        </span>
      ) : null}
      {open ? (
        <div id={listId}>
          {error ? (
            <span className="error" role="alert">
              {error}
            </span>
          ) : null}
          {downloadError ? (
            <span className="error" role="alert">
              {downloadError}
            </span>
          ) : null}
          {logs === null ? (
            <p className="muted printer-map-meta">{error && !loading ? "" : "Loading logs…"}</p>
          ) : logs.length === 0 ? (
            <p className="muted printer-map-meta">
              No logs yet. Press Get log, or the app sends one by itself after a freeze.
            </p>
          ) : (
            <ul className="printer-log-list" aria-label={`Logs of ${agentId}`}>
              {logs.map((log) => (
                <li key={log.id} className="printer-log-row" data-reason={log.reason}>
                  <span id={`${listId}-${log.id}`} className="printer-log-row-text">
                    {logTime(log.created_at, shop.timezone)} · {printLogReasonLabel(log.reason)} ·{" "}
                    {formatLogSize(log.size)}
                  </span>
                  <span className="printer-log-row-buttons">
                    <AdminAction
                      type="button"
                      className="btn btn-ghost"
                      icon="eye"
                      showLabel
                      label="View"
                      aria-describedby={`${listId}-${log.id}`}
                      onClick={() => onView(log)}
                    />
                    <AdminAction
                      type="button"
                      className="btn btn-ghost"
                      icon="download"
                      showLabel
                      label={downloading === log.id ? "…" : "Download .txt"}
                      aria-describedby={`${listId}-${log.id}`}
                      disabled={downloading === log.id}
                      onClick={() => void download(log)}
                    />
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
      ) : null}
    </div>
  );
}

/** Log text cache + fetch (`GET …/logs/<log_id>/`, audited server side). */
export function useLogText(shopId: string) {
  const cache = useRef(new Map<string, OpsAgentLogText>());
  return useCallback(
    async (agentPk: string, logId: string): Promise<OpsAgentLogText> => {
      const hit = cache.current.get(logId);
      if (hit) return hit;
      const data = await api<OpsAgentLogText>(
        `/ops/tenants/${shopId}/print-agents/${agentPk}/logs/${logId}/`,
        opsApi,
      );
      cache.current.set(logId, data);
      return data;
    },
    [shopId],
  );
}

export type LogViewTarget = { agentPk: string; agentId: string; log: OpsAgentLogRow };

/** Log viewer: monospaced, scrolled to the end (newest lines), Download .txt. */
export function PrintLogViewer({
  shop,
  target,
  fetchText,
  onClose,
}: {
  shop: ShopRef;
  target: LogViewTarget | null;
  fetchText: (agentPk: string, logId: string) => Promise<OpsAgentLogText>;
  onClose: () => void;
}) {
  const [data, setData] = useState<OpsAgentLogText | null>(null);
  const [error, setError] = useState<string | null>(null);
  const preRef = useRef<HTMLPreElement>(null);
  const agentPk = target?.agentPk;
  const logId = target?.log.id;

  useEffect(() => {
    if (!agentPk || !logId) return;
    let cancelled = false;
    setData(null);
    setError(null);
    fetchText(agentPk, logId)
      .then((d) => {
        if (!cancelled) setData(d);
      })
      .catch((err) => {
        if (!cancelled) setError(errorWithRef(err, "Could not load the log"));
      });
    return () => {
      cancelled = true;
    };
  }, [agentPk, logId, fetchText]);

  useEffect(() => {
    const pre = preRef.current;
    if (pre && data) pre.scrollTop = pre.scrollHeight;
  }, [data]);

  const log = data || target?.log;
  const title = target ? `Log · ${target.agentId}` : "Log";

  return (
    <AdminDrawer open={Boolean(target)} title={title} onClose={onClose} wide>
      {target && log ? (
        <>
          <div className="printer-log-head">
            <span>
              {logTime(log.created_at, shop.timezone)} · {printLogReasonLabel(log.reason)} ·{" "}
              {formatLogSize(log.size)}
              {log.agent_version ? ` · v${log.agent_version}` : ""}
              {log.computer ? ` · ${log.computer}` : ""}
            </span>
            <AdminAction
              type="button"
              className="btn btn-secondary"
              icon="download"
              showLabel
              label="Download .txt"
              disabled={!data}
              onClick={() =>
                data &&
                downloadPrintLog(
                  printLogFileName(shop.slug, target.agentId, data.created_at, shop.timezone),
                  data.text,
                )
              }
            />
          </div>
          {error ? (
            <div className="error" role="alert">
              {error}
            </div>
          ) : !data ? (
            <p className="muted" role="status">
              Loading the log…
            </p>
          ) : data.text ? (
            <pre
              ref={preRef}
              className="printer-log-text"
              // A scrolling log takes keyboard focus so arrow keys / Page Up scroll it.
              // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
              tabIndex={0}
              aria-label={`Log text of ${target.agentId}, newest lines at the end`}
            >
              {data.text}
            </pre>
          ) : (
            <p className="muted">This log is empty.</p>
          )}
        </>
      ) : null}
    </AdminDrawer>
  );
}
