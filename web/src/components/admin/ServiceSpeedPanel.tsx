"use client";

import { useEffect, useState } from "react";

import { ApiError } from "@/lib/admin/api";
import {
  busyHours,
  fetchServiceSpeed,
  hourRange,
  minutesText,
  rushHour,
  slowestHour,
  speedDelta,
  type HourRow,
  type ServiceSpeed,
} from "@/lib/admin/serviceSpeed";
import { formatCurrency } from "@/lib/money";

/**
 * Reports → **Service speed** (docs/v2/types/service-speed.md § 5): table time (first item sent to
 * the kitchen → bill paid) and kitchen time (send → last cooked item Ready), with the usual
 * (middle) minutes, the rush hours, the slow dishes against their own normal time.
 */
export function ServiceSpeedPanel({
  from,
  to,
  branch,
  currency,
}: {
  from: string;
  to: string;
  branch: string;
  currency: string;
}) {
  const [report, setReport] = useState<ServiceSpeed | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let live = true;
    setLoading(true);
    setError(null);
    fetchServiceSpeed(from, to, branch)
      .then((r) => {
        if (live) setReport(r);
      })
      .catch((err) => {
        if (live) setError(err instanceof ApiError ? err.message : "Could not load service speed");
      })
      .finally(() => {
        if (live) setLoading(false);
      });
    return () => {
      live = false;
    };
  }, [from, to, branch]);

  if (error) return <div className="error">{error}</div>;
  if (!report) return <p className="muted">{loading ? "Loading service speed…" : ""}</p>;

  const t = report.table;
  const k = report.kitchen;
  const tDelta = speedDelta(t.usual_minutes, t.compare_usual_minutes);
  const kDelta = speedDelta(k.usual_minutes, k.compare_usual_minutes);
  const lunch = rushHour(t.by_hour, 11, 16);
  const dinner = rushHour(t.by_hour, 18, 24);
  const kSlow = slowestHour(k.by_hour);
  const bucketTotal = t.buckets.under_30 + t.buckets.m30_60 + t.buckets.m60_90 + t.buckets.over_90;

  return (
    <div className="svc">
      <section className="panel" aria-labelledby="svc-table-title" style={{ marginTop: "1rem" }}>
        <div className="svc-head">
          <h2 id="svc-table-title">Table time</h2>
          <span className="muted">from the first item sent to the kitchen to the bill paid · dine-in tables</span>
        </div>
        {t.tables === 0 ? (
          <p className="muted">
            {t.left_out
              ? `No table visits to count — ${t.left_out} left out (paid within 5 min or open over 4 hours, e.g. tests or a table left open).`
              : "No paid table bills in these dates."}
          </p>
        ) : (
          <>
            <div className="report-compare__tiles">
              <Tile label="Usual table time" value={minutesText(t.usual_minutes)} delta={tDelta} />
              <Tile label="Tables served" value={String(t.tables)} />
              {lunch ? (
                <Tile label={`Lunch rush ${hourRange(lunch.hour)}`} value={minutesText(lunch.usual_minutes)} note={`${lunch.tables} tables`} />
              ) : null}
              {dinner ? (
                <Tile label={`Dinner rush ${hourRange(dinner.hour)}`} value={minutesText(dinner.usual_minutes)} note={`${dinner.tables} tables`} />
              ) : null}
            </div>
            <div className="svc-two">
              <HourBars title="Usual table time by hour" rows={busyHours(t.by_hour)} unit="tables" />
              <div className="svc-card">
                <h3>How long tables stayed</h3>
                <div className="svc-stack" role="img" aria-label={`Under 30 min ${t.buckets.under_30}, 30 to 60 min ${t.buckets.m30_60}, 60 to 90 min ${t.buckets.m60_90}, over 90 min ${t.buckets.over_90}`}>
                  {(
                    [
                      ["under_30", "svc-b1"],
                      ["m30_60", "svc-b2"],
                      ["m60_90", "svc-b3"],
                      ["over_90", "svc-b4"],
                    ] as const
                  ).map(([key, cls]) => {
                    const n = t.buckets[key];
                    const pct = bucketTotal ? Math.round((n / bucketTotal) * 100) : 0;
                    return n ? (
                      <span key={key} className={cls} style={{ width: `${(n / bucketTotal) * 100}%` }}>
                        {pct >= 8 ? `${pct}%` : ""}
                      </span>
                    ) : null;
                  })}
                </div>
                <div className="svc-legend">
                  <span><i className="svc-b1" />under 30 min · {t.buckets.under_30}</span>
                  <span><i className="svc-b2" />30–60 · {t.buckets.m30_60}</span>
                  <span><i className="svc-b3" />60–90 · {t.buckets.m60_90}</span>
                  <span><i className="svc-b4" />over 90 · {t.buckets.over_90}</span>
                </div>
              </div>
            </div>
            {t.longest.length ? (
              <div className="svc-card">
                <h3>Longest tables</h3>
                <div className="admin-table-scroll">
                  <table className="table svc-table">
                    <thead>
                      <tr>
                        <th>Table</th>
                        <th>Order</th>
                        <th>Started</th>
                        <th>Paid</th>
                        <th className="num">Time</th>
                        <th className="num">Bill</th>
                        <th>Waiter</th>
                      </tr>
                    </thead>
                    <tbody>
                      {t.longest.map((row) => (
                        <tr key={row.order_id}>
                          <td>{row.table_label}</td>
                          <td>{row.order_number}</td>
                          <td>{clock(row.started_at)}</td>
                          <td>{clock(row.paid_at)}</td>
                          <td className="num svc-late">{minutesText(row.minutes)}</td>
                          <td className="num">{formatCurrency(row.bill_total, currency)}</td>
                          <td>{row.waiter || "—"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <p className="muted svc-note">A long table with a big bill is often a family party, not a slow service.</p>
              </div>
            ) : null}
          </>
        )}
      </section>

      <section className="panel" aria-labelledby="svc-kitchen-title" style={{ marginTop: "1rem" }}>
        <div className="svc-head">
          <h2 id="svc-kitchen-title">Kitchen time</h2>
          <span className="muted">from Send to kitchen until the last cooked item is Ready on the kitchen screen</span>
        </div>
        {!k.available ? (
          <p className="muted">Needs the kitchen screen (KDS): the cook's Ready tap is when a dish is done.</p>
        ) : k.sends === 0 ? (
          <p className="muted">
            No kitchen times yet. They are counted from the day this report started, every time the kitchen taps
            Ready. Items with cooking time off (drinks, ready snacks) are left out — MeelMate support sets which ones.
          </p>
        ) : (
          <>
            <div className="report-compare__tiles">
              <Tile label="Usual order ready in" value={minutesText(k.usual_minutes)} delta={kDelta} />
              <Tile
                label="Orders on time"
                value={k.on_time_percent == null ? "—" : `${Math.round(k.on_time_percent)}%`}
                note="each dish against its own normal time"
              />
              {kSlow ? (
                <Tile label="Slowest hour" value={hourRange(kSlow.hour)} note={`${minutesText(kSlow.usual_minutes)} usual`} />
              ) : null}
              <Tile label="Kitchen sends" value={String(k.sends)} note={k.left_out ? `${k.left_out} left out` : undefined} />
            </div>
            <div className="svc-two">
              <div className="svc-card">
                <h3>Slow dishes (against their own normal time)</h3>
                {k.slow_items.length === 0 ? (
                  <p className="muted">Not enough orders of a dish yet (3 or more in these dates).</p>
                ) : (
                  <div className="admin-table-scroll">
                    <table className="table svc-table">
                      <thead>
                        <tr>
                          <th>Dish</th>
                          <th className="num">Normal</th>
                          <th className="num">These dates</th>
                          <th className="num">Late</th>
                          <th className="num">Made</th>
                        </tr>
                      </thead>
                      <tbody>
                        {k.slow_items.map((it) => {
                          const slower =
                            it.usual_minutes != null && it.normal_minutes != null && it.usual_minutes > it.normal_minutes + 0.5;
                          return (
                            <tr key={it.menu_item_id}>
                              <td>{it.name}</td>
                              <td className="num">
                                {minutesText(it.normal_minutes)}
                                {it.normal_source === "set" ? <span className="muted"> (set)</span> : null}
                              </td>
                              <td className={`num${slower ? " svc-late" : ""}`}>{minutesText(it.usual_minutes)}</td>
                              <td className={`num${it.late_percent >= 25 ? " svc-late" : ""}`}>{Math.round(it.late_percent)}%</td>
                              <td className="num">{it.made}</td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
                <p className="muted svc-note">
                  Normal = the dish's usual time in this shop over the last 30 days (or the minutes MeelMate support set). Late = more
                  than 5 min over normal.
                </p>
              </div>
              <HourBars title="Usual order ready time by hour" rows={busyHours(k.by_hour)} unit="sends" />
            </div>
            {k.left_out ? (
              <p className="muted svc-note">
                Left out: {k.left_out} send{k.left_out === 1 ? "" : "s"} where Ready was never tapped, tapped within 30 sec
                (a mistake) or after 90 min (forgotten).
              </p>
            ) : null}
          </>
        )}
      </section>
    </div>
  );
}

function Tile({
  label,
  value,
  delta,
  note,
}: {
  label: string;
  value: string;
  delta?: { text: string; good: boolean } | null;
  note?: string;
}) {
  return (
    <div className="report-tile">
      <div className="stat-label">{label}</div>
      <div className="stat-value">{value}</div>
      {delta ? (
        <div className={`report-tile__delta svc-delta${delta.good ? " is-good" : " is-bad"}`}>{delta.text}</div>
      ) : note ? (
        <div className="report-tile__delta muted">{note}</div>
      ) : null}
    </div>
  );
}

function HourBars({ title, rows, unit }: { title: string; rows: HourRow[]; unit: "tables" | "sends" }) {
  const max = Math.max(1, ...rows.map((r) => r.usual_minutes ?? 0));
  const worst = slowestHour(rows);
  return (
    <div className="svc-card">
      <h3>{title}</h3>
      {rows.length === 0 ? (
        <p className="muted">Nothing in these dates.</p>
      ) : (
        <ul className="svc-bars">
          {rows.map((r) => {
            const n = unit === "tables" ? r.tables : r.sends;
            return (
              <li key={r.hour}>
                <span className="svc-bars__hour">{hourRange(r.hour)}</span>
                <span className="svc-bars__track" aria-hidden="true">
                  <span
                    className={`svc-bars__fill${worst?.hour === r.hour ? " is-worst" : ""}`}
                    style={{ width: `${((r.usual_minutes ?? 0) / max) * 100}%` }}
                  />
                </span>
                <span className="svc-bars__val">
                  {minutesText(r.usual_minutes)} <span className="muted">· {n}</span>
                </span>
              </li>
            );
          })}
        </ul>
      )}
      <p className="muted svc-note">Bar = the usual (middle) minutes · number = {unit} in that hour.</p>
    </div>
  );
}

function clock(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? "—"
    : d.toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" });
}
