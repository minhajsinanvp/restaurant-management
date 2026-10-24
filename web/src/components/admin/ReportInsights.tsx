"use client";

import { useId, useState } from "react";

import {
  activeHours,
  formatMoney,
  hourLabel,
  percentChange,
  type DayReport,
  type HourSales,
} from "@/lib/admin/dayReport";

/** "₹1.2K", "₹1.5L" — chart axis and the peak label only; tables keep full amounts. */
function compactMoney(amount: number, currency: string): string {
  try {
    return new Intl.NumberFormat("en-IN", {
      style: "currency",
      currency,
      notation: "compact",
      maximumFractionDigits: 1,
    }).format(amount);
  } catch {
    return String(Math.round(amount));
  }
}

/**
 * This period vs the same number of days just before it (reporting.md `compare`): sales, bills,
 * average bill, each with a signed change, an arrow and the period it compares with.
 */
export function ReportCompare({ report }: { report: DayReport }) {
  const prev = report.compare;
  if (!prev) return null;
  const cur = report.currency_code;
  const tiles = [
    {
      label: "Sales",
      value: formatMoney(cur, report.sales_total),
      before: formatMoney(cur, prev.sales_total),
      change: percentChange(report.sales_total, prev.sales_total),
    },
    {
      label: "Bills",
      value: String(report.closed_invoices),
      before: String(prev.closed_invoices),
      change: percentChange(report.closed_invoices, prev.closed_invoices),
    },
    {
      label: "Average bill",
      value: formatMoney(cur, report.avg_bill ?? "0"),
      before: formatMoney(cur, prev.avg_bill),
      change: percentChange(report.avg_bill ?? "0", prev.avg_bill),
    },
  ];
  const period = prev.date_from === prev.date_to ? prev.date_from : `${prev.date_from} → ${prev.date_to}`;
  return (
    <section className="panel report-compare" aria-labelledby="report-compare-title">
      <h2 id="report-compare-title">vs previous period</h2>
      <p className="muted" style={{ marginTop: 0 }}>
        Compared with {period}
      </p>
      <div className="report-compare__tiles">
        {tiles.map((t) => (
          <div key={t.label} className="report-tile">
            <div className="stat-label">{t.label}</div>
            <div className="stat-value">{t.value}</div>
            <div className="report-tile__delta">
              {t.change === null ? (
                <span className="muted">No sales before to compare</span>
              ) : (
                <>
                  <span
                    className={`report-delta ${t.change > 0 ? "is-up" : t.change < 0 ? "is-down" : "is-flat"}`}
                    aria-hidden="true"
                  >
                    {t.change > 0 ? "▲" : t.change < 0 ? "▼" : "•"}
                  </span>
                  <span>
                    {t.change > 0 ? "+" : ""}
                    {t.change}% <span className="muted">(was {t.before})</span>
                  </span>
                </>
              )}
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}

const CHART_H = 180;
const PAD_TOP = 22; // room for the peak label
const PAD_BOTTOM = 26; // hour labels
const PAD_LEFT = 56; // y ticks
const SLOT = 34;
const BAR_W = 22; // ≤ 24 px, the slot's rest is air

/** Rounded-up nice axis top: 1, 2, 2.5, 5 × 10^n. */
function niceMax(v: number): number {
  if (v <= 0) return 1;
  const p = 10 ** Math.floor(Math.log10(v));
  for (const m of [1, 2, 2.5, 5, 10]) if (m * p >= v) return m * p;
  return 10 * p;
}

/**
 * Sales by hour (reporting.md `by_hour`): one series, so no legend; hover a column for its bills
 * and sales, the busiest hour is labelled, and "Show as table" gives every value.
 */
export function HourlySalesChart({ rows, currency }: { rows: HourSales[]; currency: string }) {
  const [hover, setHover] = useState<number | null>(null);
  const [asTable, setAsTable] = useState(false);
  const tableId = useId();
  const shown = activeHours(rows);
  const max = Math.max(0, ...shown.map((r) => Number(r.sales)));
  const top = niceMax(max);
  const plotH = CHART_H - PAD_TOP - PAD_BOTTOM;
  const width = PAD_LEFT + shown.length * SLOT + 8;
  const y = (v: number) => PAD_TOP + plotH - (v / top) * plotH;
  const peak = shown.reduce<HourSales | null>((best, r) => (!best || Number(r.sales) > Number(best.sales) ? r : best), null);
  const ticks = [0, top / 2, top];
  const hovered = hover === null ? null : shown.find((r) => r.hour === hover) ?? null;

  if (max === 0) {
    return (
      <section className="panel" aria-labelledby="hourly-title">
        <h2 id="hourly-title">Sales by hour</h2>
        <p className="muted">No closed bills in this period.</p>
      </section>
    );
  }

  return (
    <section className="panel hourly" aria-labelledby="hourly-title">
      <div className="hourly__head">
        <h2 id="hourly-title">Sales by hour</h2>
        <button
          type="button"
          className="btn btn-ghost"
          aria-expanded={asTable}
          aria-controls={tableId}
          onClick={() => setAsTable((v) => !v)}
        >
          {asTable ? "Show chart" : "Show as table"}
        </button>
      </div>
      {peak ? (
        <p className="muted" style={{ marginTop: 0 }}>
          Busiest hour: <strong>{hourLabel(peak.hour)}</strong> · {formatMoney(currency, peak.sales)} from{" "}
          {peak.bills} bill{peak.bills === 1 ? "" : "s"}
        </p>
      ) : null}

      {asTable ? (
        <div className="admin-table-scroll" id={tableId} role="region" aria-label="Sales by hour" tabIndex={0}>
          <table className="table">
            <thead>
              <tr>
                <th>Hour</th>
                <th>Bills</th>
                <th>Sales</th>
              </tr>
            </thead>
            <tbody>
              {shown.map((r) => (
                <tr key={r.hour}>
                  <td>{hourLabel(r.hour)}</td>
                  <td>{r.bills}</td>
                  <td>{formatMoney(currency, r.sales)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="hourly__plot" onPointerLeave={() => setHover(null)}>
          <svg
            viewBox={`0 0 ${width} ${CHART_H}`}
            role="img"
            aria-label={`Sales by hour, ${hourLabel(shown[0].hour)} to ${hourLabel(shown[shown.length - 1].hour)}. Busiest ${
              peak ? hourLabel(peak.hour) : ""
            }. Use Show as table for every value.`}
          >
            {ticks.map((t) => (
              <g key={t}>
                <line className="hourly__grid" x1={PAD_LEFT} x2={width - 4} y1={y(t)} y2={y(t)} />
                <text className="hourly__tick" x={PAD_LEFT - 8} y={y(t) + 4} textAnchor="end">
                  {compactMoney(t, currency)}
                </text>
              </g>
            ))}
            {shown.map((r, i) => {
              const v = Number(r.sales);
              const x = PAD_LEFT + i * SLOT + (SLOT - BAR_W) / 2;
              const h = Math.max(0, y(0) - y(v));
              const radius = Math.min(4, h);
              return (
                <g key={r.hour}>
                  {h > 0 ? (
                    <path
                      className={`hourly__bar${hover === r.hour ? " is-hover" : ""}`}
                      // 4 px rounded top, square at the baseline.
                      d={`M${x},${y(0)} V${y(v) + radius} Q${x},${y(v)} ${x + radius},${y(v)} H${x + BAR_W - radius} Q${
                        x + BAR_W
                      },${y(v)} ${x + BAR_W},${y(v) + radius} V${y(0)} Z`}
                    />
                  ) : null}
                  {peak && r.hour === peak.hour ? (
                    <text className="hourly__peak" x={x + BAR_W / 2} y={y(v) - 6} textAnchor="middle">
                      {compactMoney(v, currency)}
                    </text>
                  ) : null}
                  {i % 2 === 0 || shown.length <= 12 ? (
                    <text className="hourly__tick" x={x + BAR_W / 2} y={CHART_H - 8} textAnchor="middle">
                      {hourLabel(r.hour).replace(" ", "")}
                    </text>
                  ) : null}
                  {/* Hit area: the whole slot, taller than the bar. */}
                  <rect
                    x={PAD_LEFT + i * SLOT}
                    y={PAD_TOP}
                    width={SLOT}
                    height={plotH}
                    fill="transparent"
                    onPointerEnter={() => setHover(r.hour)}
                    onClick={() => setHover(r.hour)}
                  />
                </g>
              );
            })}
            <line className="hourly__axis" x1={PAD_LEFT} x2={width - 4} y1={y(0)} y2={y(0)} />
          </svg>
          {hovered ? (
            <div
              className="hourly__tip"
              role="status"
              style={{ left: `${((PAD_LEFT + shown.indexOf(hovered) * SLOT + SLOT / 2) / width) * 100}%` }}
            >
              <strong>{hourLabel(hovered.hour)}</strong>
              <span>{formatMoney(currency, hovered.sales)}</span>
              <span className="muted">
                {hovered.bills} bill{hovered.bills === 1 ? "" : "s"}
              </span>
            </div>
          ) : null}
        </div>
      )}
    </section>
  );
}

/** Best sellers next to the slowest items of the period (reporting.md `top_items`, `slow_items`). */
export function ItemRankTables({ report }: { report: DayReport }) {
  const cur = report.currency_code;
  const lists = [
    { title: "Best sellers", rows: report.top_items, empty: "No closed sales in this period." },
    {
      title: "Slow items",
      rows: report.slow_items ?? [],
      empty: "Every item sold well.",
      hint: "Fewest sold in this period, including items that didn't sell at all.",
    },
  ];
  return (
    <div className="grid-2" style={{ marginTop: "1rem" }}>
      {lists.map((l) => (
        <section key={l.title} className="panel" aria-label={l.title}>
          <h2>{l.title}</h2>
          {l.hint ? (
            <p className="muted" style={{ marginTop: 0 }}>
              {l.hint}
            </p>
          ) : null}
          {l.rows.length === 0 ? (
            <p className="muted">{l.empty}</p>
          ) : (
            <div className="admin-table-scroll" role="region" aria-label={l.title} tabIndex={0}>
              <table className="table">
                <thead>
                  <tr>
                    <th>Item</th>
                    <th>Qty</th>
                    <th>Revenue</th>
                  </tr>
                </thead>
                <tbody>
                  {l.rows.map((row) => (
                    <tr key={row.name}>
                      <td>{row.name}</td>
                      <td>{Number(row.quantity)}</td>
                      <td>{formatMoney(cur, row.revenue)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      ))}
    </div>
  );
}
