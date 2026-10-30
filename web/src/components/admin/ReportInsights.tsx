"use client";

import { useId, useLayoutEffect, useState } from "react";

import {
  activeHours,
  bestByMoney,
  formatMoney,
  hourLabel,
  itemSalesBase,
  manyPlatesLittleMoney,
  notSelling,
  percentChange,
  periodDays,
  platesLabel,
  qtyLabel,
  shareLabel,
  sharePct,
  type DayReport,
  type HourSales,
} from "@/lib/admin/dayReport";
import { formatMenuMoney } from "@/lib/money";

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
const PAD_RIGHT = 8;
const SLOT = 34; // until the panel is measured; also the slot every hour label fits in
const MIN_SLOT = 28; // narrower panels scroll sideways
const MAX_BAR_W = 24; // the slot's rest is air

/** Content width of `el`, kept up to date; null until measured. */
function useBoxWidth(el: HTMLElement | null): number | null {
  const [width, setWidth] = useState<number | null>(null);
  useLayoutEffect(() => {
    if (!el) return;
    setWidth(Math.floor(el.clientWidth));
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)));
    observer.observe(el);
    return () => observer.disconnect();
  }, [el]);
  return width;
}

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
 * Drawn at the panel's real width (never zoomed), so text stays 11 px and the chart 180 px tall.
 */
export function HourlySalesChart({ rows, currency }: { rows: HourSales[]; currency: string }) {
  const [hover, setHover] = useState<number | null>(null);
  const [asTable, setAsTable] = useState(false);
  const [plotEl, setPlotEl] = useState<HTMLDivElement | null>(null);
  const boxWidth = useBoxWidth(plotEl);
  const tableId = useId();
  const shown = activeHours(rows);
  const max = Math.max(0, ...shown.map((r) => Number(r.sales)));
  const top = niceMax(max);
  const plotH = CHART_H - PAD_TOP - PAD_BOTTOM;
  const slot =
    boxWidth === null ? SLOT : Math.max(MIN_SLOT, (boxWidth - PAD_LEFT - PAD_RIGHT) / shown.length);
  const barW = Math.min(MAX_BAR_W, Math.round(slot * 0.65));
  const width = PAD_LEFT + shown.length * slot + PAD_RIGHT;
  const everyLabel = slot >= SLOT || shown.length <= 12;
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
        <div className="hourly__plot" ref={setPlotEl} onPointerLeave={() => setHover(null)}>
          <svg
            width={width}
            height={CHART_H}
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
              const x = PAD_LEFT + i * slot + (slot - barW) / 2;
              const h = Math.max(0, y(0) - y(v));
              const radius = Math.min(4, h);
              return (
                <g key={r.hour}>
                  {h > 0 ? (
                    <path
                      className={`hourly__bar${hover === r.hour ? " is-hover" : ""}`}
                      // 4 px rounded top, square at the baseline.
                      d={`M${x},${y(0)} V${y(v) + radius} Q${x},${y(v)} ${x + radius},${y(v)} H${x + barW - radius} Q${
                        x + barW
                      },${y(v)} ${x + barW},${y(v) + radius} V${y(0)} Z`}
                    />
                  ) : null}
                  {peak && r.hour === peak.hour ? (
                    <text className="hourly__peak" x={x + barW / 2} y={y(v) - 6} textAnchor="middle">
                      {compactMoney(v, currency)}
                    </text>
                  ) : null}
                  {i % 2 === 0 || everyLabel ? (
                    <text className="hourly__tick" x={x + barW / 2} y={CHART_H - 8} textAnchor="middle">
                      {hourLabel(r.hour).replace(" ", "")}
                    </text>
                  ) : null}
                  {/* Hit area: the whole slot, taller than the bar. */}
                  <rect
                    x={PAD_LEFT + i * slot}
                    y={PAD_TOP}
                    width={slot}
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
              style={{ left: PAD_LEFT + shown.indexOf(hovered) * slot + slot / 2 }}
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

/**
 * Item fact cards, best sellers by money (bars) and slow items (reporting.md § UI, 2026-10-30):
 * each size stays its own row. Slow items and "Not selling" need `slow_items` (older API: left out).
 */
export function ItemInsights({ report }: { report: DayReport }) {
  const money = (amount: string) => formatMenuMoney(amount, report.currency_code);
  const base = itemSalesBase(report);
  const best = bestByMoney(report);
  const star = best[0];
  const mostOrdered = report.top_items[0];
  const many = manyPlatesLittleMoney(report);
  const slowKnown = Boolean(report.slow_items);
  const slow = notSelling(report);
  const top = star ? Number(star.revenue) : 0;
  const days = periodDays(report);

  return (
    <>
      {star || many || slowKnown ? (
        <section className="rpt-facts" aria-label="Item highlights">
          {star ? (
            <div className="rpt-fact is-star">
              <span className="rpt-kicker">Star dish</span>
              <strong className="rpt-fact__title">{star.name}</strong>
              <span className="rpt-fact__line">
                {money(star.revenue)} · {shareLabel(sharePct(star.revenue, base))} of your sales
              </span>
              <span className="rpt-fact__sub">
                {platesLabel(star.quantity)}
                {mostOrdered && mostOrdered.name !== star.name
                  ? ` · most ordered: ${mostOrdered.name}, ${platesLabel(mostOrdered.quantity)}`
                  : ""}
              </span>
            </div>
          ) : null}
          {many ? (
            <div className="rpt-fact">
              <span className="rpt-kicker">Many plates, little money</span>
              <strong className="rpt-fact__title">{many.items.map((it) => it.name).join(", ")}</strong>
              <span className="rpt-fact__line">
                {qtyLabel(many.plates)} of {qtyLabel(report.items_sold?.quantity ?? 0)} plates, only{" "}
                {money(many.revenue)} ({shareLabel(many.moneyPct)})
              </span>
              <span className="rpt-fact__sub">Ordered often, but they bring little money.</span>
            </div>
          ) : null}
          {slowKnown ? (
            slow.count > 0 ? (
              <div className="rpt-fact is-warn">
                <span className="rpt-kicker">Not selling</span>
                <strong className="rpt-fact__title">
                  {slow.count} {slow.count === 1 ? "item" : "items"} sold nothing
                </strong>
                <span className="rpt-fact__line">
                  {slow.names.slice(0, 3).join(", ")}
                  {slow.count > 3 ? ` and ${slow.count - 3} more` : ""}
                </span>
                <span className="rpt-fact__sub">Full list in Slow items.</span>
              </div>
            ) : (
              <div className="rpt-fact">
                <span className="rpt-kicker">Not selling</span>
                <strong className="rpt-fact__title">Every item sold</strong>
                {slow.low[0] ? (
                  <span className="rpt-fact__sub">
                    Slowest: {slow.low[0].name}, {platesLabel(slow.low[0].quantity)}
                  </span>
                ) : null}
              </div>
            )
          ) : null}
        </section>
      ) : null}

      <div className="rpt-items">
        <section className="panel" aria-labelledby="best-sellers-title">
          <div className="rpt-head">
            <h2 id="best-sellers-title">Best sellers, by money</h2>
            <p className="muted">Bar = money · % of your sales</p>
          </div>
          {best.length === 0 ? (
            <p className="muted">No closed sales in this period.</p>
          ) : (
            <ol className="rpt-bars">
              {best.map((row, i) => (
                <li key={`${row.name}-${i}`}>
                  <span className="rpt-bars__name">
                    <span>{row.name}</span>
                    <span className="rpt-bars__sub">{platesLabel(row.quantity)}</span>
                  </span>
                  <span className="rpt-track" aria-hidden="true">
                    <span
                      className={`rpt-fill${i === 0 ? " is-top" : ""}`}
                      style={{ width: `${top > 0 ? (Number(row.revenue) / top) * 100 : 0}%` }}
                    />
                  </span>
                  <span className="rpt-bars__money">{money(row.revenue)}</span>
                  <span className="rpt-bars__pct">{shareLabel(sharePct(row.revenue, base))}</span>
                </li>
              ))}
            </ol>
          )}
        </section>

        {slowKnown ? (
          <section className="panel" aria-labelledby="slow-items-title">
            <div className="rpt-head">
              <h2 id="slow-items-title">Slow items</h2>
            </div>
            {slow.count > 0 ? (
              <>
                <h3 className="rpt-kicker is-warn">Sold nothing ({slow.count})</h3>
                <ul className="rpt-chips">
                  {slow.names.map((name, i) => (
                    <li key={`${name}-${i}`}>{name}</li>
                  ))}
                  {slow.more > 0 ? <li className="is-more">+ {slow.more} more</li> : null}
                </ul>
              </>
            ) : (
              <p className="muted">Every item on the menu sold at least once.</p>
            )}
            {slow.low.length > 0 ? (
              <>
                <h3 className="rpt-kicker">Sold only a little</h3>
                <ul className="rpt-low">
                  {slow.low.map((row, i) => (
                    <li key={`${row.name}-${i}`}>
                      <span>{row.name}</span>
                      <span className="muted">
                        {platesLabel(row.quantity)} · <strong>{money(row.revenue)}</strong>
                      </span>
                    </li>
                  ))}
                </ul>
              </>
            ) : null}
            {slow.count > 0 && days < 7 ? (
              <p className="muted rpt-hint">
                {days === 1 ? "One day is" : "A few days are"} short. Check <strong>Last 7 days</strong>{" "}
                before taking an item off the menu.
              </p>
            ) : null}
          </section>
        ) : null}
      </div>
    </>
  );
}
