"use client";

import { Fragment, useState } from "react";

import { AdminAction } from "@/components/admin/AdminAction";
import {
  httpStatusTone,
  opsTime,
  REQUEST_LOG_LIMIT,
  requestTarget,
  type DeviceRequestLogRow,
} from "@/lib/opsBiometric";

const LOG_TIME: Intl.DateTimeFormatOptions = { second: "2-digit" };

/**
 * What the device sent and what MeelMate answered (7-day debug log, newest first). Bodies are
 * already redacted by the server. Each row expands to show the body and the reply.
 */
export function RequestLogTable({
  rows,
  error,
  loading,
  onRefresh,
}: {
  rows: DeviceRequestLogRow[] | null;
  error: string | null;
  loading: boolean;
  onRefresh: () => void;
}) {
  const [openIds, setOpenIds] = useState<Record<number, boolean>>({});

  function toggle(id: number) {
    setOpenIds((o) => ({ ...o, [id]: !o[id] }));
  }

  return (
    <div className="ops-bio-block" aria-labelledby="ops-bio-log-head">
      <div className="admin-panel-head">
        <h3 id="ops-bio-log-head">Request log</h3>
        <AdminAction
          className="btn btn-ghost"
          icon="refresh"
          label={loading ? "Loading…" : "Refresh log"}
          showLabel
          disabled={loading}
          onClick={onRefresh}
        />
      </div>
      <p className="muted">
        The last {REQUEST_LOG_LIMIT} requests from this device (kept 7 days). Fingerprint data is
        never stored. Times are in your time zone.
      </p>
      {error ? (
        <div className="error" role="alert">
          {error}
        </div>
      ) : null}
      {!rows ? (
        <p className="muted" role="status">
          {error ? "Could not load the log." : "Loading the log…"}
        </p>
      ) : rows.length === 0 ? (
        <p className="muted">No requests logged yet. Heartbeats are only logged when the profile turns that on.</p>
      ) : (
        <div className="admin-table-region">
          <span className="admin-table-hint" aria-hidden="true">
            Scroll sideways to see all columns
          </span>
          <div className="admin-table-scroll" role="region" aria-label="Request log" tabIndex={0}>
            <table className="table ops-bio-log">
              <thead>
                <tr>
                  <th scope="col">Time</th>
                  <th scope="col">Method</th>
                  <th scope="col">Path</th>
                  <th scope="col">Status</th>
                  <th scope="col">
                    <span className="att-sr">Details</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => {
                  const open = Boolean(openIds[r.id]);
                  const detailId = `ops-bio-log-${r.id}`;
                  return (
                    <Fragment key={r.id}>
                      <tr>
                        <td className="ops-bio-log-time">{opsTime(r.created_at, LOG_TIME)}</td>
                        <td>{r.method}</td>
                        <td>
                          <code>{requestTarget(r)}</code>
                        </td>
                        <td>
                          <span className="att-badge" data-tone={httpStatusTone(r.response_status)}>
                            {r.response_status}
                          </span>
                        </td>
                        <td>
                          <button
                            type="button"
                            className="ops-bio-toggle"
                            aria-expanded={open}
                            aria-controls={detailId}
                            onClick={() => toggle(r.id)}
                          >
                            {open ? "Hide" : "Show"}
                          </button>
                        </td>
                      </tr>
                      {open ? (
                        <tr className="ops-bio-log-detail" id={detailId}>
                          <td colSpan={5}>
                            <h4>Sent by the device{r.ip ? ` (from ${r.ip})` : ""}</h4>
                            <pre className="ops-bio-pre">{r.body || "(empty)"}</pre>
                            <h4>MeelMate replied</h4>
                            <pre className="ops-bio-pre">{r.response_body || "(empty)"}</pre>
                          </td>
                        </tr>
                      ) : null}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
