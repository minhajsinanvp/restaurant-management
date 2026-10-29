"use client";

import { sharePct, shareLabel } from "@/lib/admin/dayReport";
import {
  bestAvgBillKey,
  methodsInUse,
  orderStaffRows,
  PAY_METHODS,
  staffRowKey,
  staffRowName,
  takenMinusSales,
  type PayMethod,
  type StaffSalesReport,
  type StaffSalesRow,
  type StaffSalesTotals,
} from "@/lib/admin/staffSales";
import { formatMenuMoney, moneyUnits, unitsToMoney } from "@/lib/money";
import { tenantCurrency } from "@/lib/tenantLocale";

import { AdminEmptyState } from "./AdminEmptyState";

type Props = {
  /** null while loading or after an error. */
  report: StaffSalesReport | null;
  loading: boolean;
  /** API error text (already carries the request ref). */
  error: string | null;
};

type Money = (amount: string) => string;

/** On a person's card: cash is what they hold; UPI and card went to the bank. */
const CARD_METHOD_LABEL: Record<PayMethod, string> = { cash: "Cash in hand", upi: "UPI", card: "Card" };
const METHOD_LABEL: Record<PayMethod, string> = { cash: "Cash", upi: "UPI", card: "Card" };
const NONE_LABEL: Record<PayMethod, string> = { cash: "cash", upi: "UPI", card: "card" };

/** "UPI, card or tips". */
function orList(words: string[]): string {
  if (words.length <= 1) return words.join("");
  return `${words.slice(0, -1).join(", ")} or ${words[words.length - 1]}`;
}

/**
 * Admin → Reports → Staff (staff-sales.md § UI; reporting.md § UI 2026-10-30): one card per
 * person with activity in the period ("Not recorded" last), then a Money check card. A payment
 * method, or tips, shows only when the shop took money that way in the period.
 */
export function StaffSalesPanel({ report, loading, error }: Props) {
  const cur = report?.currency_code || tenantCurrency();
  const money: Money = (amount) => formatMenuMoney(amount, cur);
  const rows = report ? orderStaffRows(report.rows) : [];
  const methods = report ? methodsInUse(report.totals) : [];
  const showTips = report ? moneyUnits(report.totals.tips) > 0 : false;
  const best = bestAvgBillKey(rows);

  return (
    <section className="panel" style={{ marginTop: "1rem" }} aria-labelledby="staff-sales-title">
      <div className="rpt-head">
        <h2 id="staff-sales-title">Staff</h2>
        <p className="muted">Sales = bills from orders they took · Money = payments they took</p>
      </div>
      {error ? (
        <div className="error" role="alert">
          {error}
        </div>
      ) : null}
      {!report && loading && !error ? (
        <p className="muted" role="status">
          Loading staff sales…
        </p>
      ) : null}
      {report && rows.length === 0 ? (
        <AdminEmptyState
          icon="team"
          title="No staff activity"
          description="No orders, bills or payments in this period."
        />
      ) : null}
      {report && rows.length > 0 ? (
        <div className="staff-cards">
          {rows.map((row) => (
            <StaffCard
              key={staffRowKey(row)}
              row={row}
              totals={report.totals}
              methods={methods}
              showTips={showTips}
              best={best === staffRowKey(row)}
              money={money}
            />
          ))}
          <MoneyCheck totals={report.totals} methods={methods} showTips={showTips} money={money} />
        </div>
      ) : null}
    </section>
  );
}

function StaffCard({
  row,
  totals,
  methods,
  showTips,
  best,
  money,
}: {
  row: StaffSalesRow;
  totals: StaffSalesTotals;
  methods: PayMethod[];
  showTips: boolean;
  best: boolean;
  money: Money;
}) {
  const name = staffRowName(row);
  const user = row.user;
  const share = sharePct(row.sales_total, totals.sales_total);
  const gap = moneyUnits(takenMinusSales(row));
  return (
    <article className={`staff-card${user ? "" : " admin-staff-unrecorded"}`} aria-label={name}>
      <div className="staff-card__who">
        <span className="staff-card__avatar" aria-hidden="true">
          {name.charAt(0).toUpperCase()}
        </span>
        <span>
          <span className="admin-staff-name">{name}</span>
          {user ? (
            <span className="admin-staff-sub admin-staff-role">
              {user.role}
              {user.is_active === false ? (
                <>
                  {" "}
                  <span className="admin-status" data-status="off">
                    inactive
                  </span>
                </>
              ) : null}
            </span>
          ) : null}
        </span>
      </div>

      <div className="staff-card__sales">
        <div className="staff-card__line">
          <span className="staff-card__big">{money(row.sales_total)}</span>
          {share !== null ? <span className="staff-card__share">{shareLabel(share)} of sales</span> : null}
        </div>
        {share !== null ? (
          <span className="rpt-track" aria-hidden="true">
            <span className="rpt-fill is-top" style={{ width: `${Math.min(100, share)}%` }} />
          </span>
        ) : null}
      </div>

      <dl className="staff-card__stats">
        <div>
          <dt>Bills</dt>
          <dd>{row.bills}</dd>
        </div>
        <div>
          <dt>Avg bill</dt>
          <dd>
            {money(row.avg_bill)}
            {best ? <span className="rpt-badge">best</span> : null}
          </dd>
        </div>
        <div>
          <dt>Orders</dt>
          <dd>
            {row.orders}
            {row.cancelled_orders > 0 ? (
              <span className="staff-card__cancelled"> · {row.cancelled_orders} cancelled</span>
            ) : null}
          </dd>
        </div>
        {showTips ? (
          <div>
            <dt>Tips</dt>
            <dd>{money(row.tips)}</dd>
          </div>
        ) : null}
      </dl>

      <div className="staff-card__money">
        {methods.length === 0 ? (
          <p className="staff-card__note">No money taken</p>
        ) : (
          methods.map((m, i) => (
            <div key={m} className={`staff-card__line${i === 0 ? " is-main" : ""}`}>
              <span>{CARD_METHOD_LABEL[m]}</span>
              <strong>{money(row.collected[m])}</strong>
            </div>
          ))
        )}
        {gap !== 0 ? (
          <p className="staff-card__note">
            {money(unitsToMoney(Math.abs(gap)))}{" "}
            {gap > 0
              ? "more than own sales: took payment on others' bills."
              : "less than own sales: others took payment on their bills."}
          </p>
        ) : null}
      </div>
    </article>
  );
}

/** Sales vs money taken in, money per method, and the methods (and tips) that had nothing. */
function MoneyCheck({
  totals,
  methods,
  showTips,
  money,
}: {
  totals: StaffSalesTotals;
  methods: PayMethod[];
  showTips: boolean;
  money: Money;
}) {
  const diff = moneyUnits(totals.collected_total) - moneyUnits(totals.sales_total);
  const none = [
    ...PAY_METHODS.filter((m) => !methods.includes(m)).map((m) => NONE_LABEL[m]),
    ...(showTips ? [] : ["tips"]),
  ];
  return (
    <article className="staff-card staff-check" aria-labelledby="money-check-title">
      <h3 id="money-check-title" className="rpt-kicker">
        Money check
      </h3>
      <div className="staff-card__line">
        <span>Sales</span>
        <strong>{money(totals.sales_total)}</strong>
      </div>
      <div className="staff-card__line">
        <span>Money taken in</span>
        <strong>{money(totals.collected_total)}</strong>
      </div>
      {diff === 0 ? (
        <p className="staff-check__ok">
          <svg
            aria-hidden="true"
            width="18"
            height="18"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2.4"
            strokeLinecap="round"
            strokeLinejoin="round"
          >
            <path d="M20 6 9 17l-5-5" />
          </svg>
          Matches. Nothing missing.
        </p>
      ) : (
        <p className="staff-check__off">
          Differs by {money(unitsToMoney(Math.abs(diff)))}. Usually a bill paid on a different day than it
          was closed.
        </p>
      )}
      <div className="staff-check__split">
        {methods.map((m) => (
          <div key={m} className="staff-card__line">
            <span>{METHOD_LABEL[m]}</span>
            <strong>{money(totals.collected[m])}</strong>
          </div>
        ))}
        {showTips ? (
          <div className="staff-card__line">
            <span>Tips</span>
            <strong>{money(totals.tips)}</strong>
          </div>
        ) : null}
        {none.length > 0 ? <p className="staff-card__note">No {orList(none)} in this period.</p> : null}
      </div>
    </article>
  );
}
