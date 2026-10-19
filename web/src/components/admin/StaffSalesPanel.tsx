"use client";

import {
  avgBill,
  orderStaffRows,
  staffRowName,
  type StaffSalesReport,
  type StaffSalesRow,
} from "@/lib/admin/staffSales";
import { formatCurrency } from "@/lib/money";
import { tenantCurrency } from "@/lib/tenantLocale";

import { AdminEmptyState } from "./AdminEmptyState";

type Props = {
  /** null while loading or after an error. */
  report: StaffSalesReport | null;
  loading: boolean;
  /** API error text (already carries the request ref). */
  error: string | null;
};

/**
 * Admin → Reports → Staff (docs/v2/types/staff-sales.md § UI): one row per person with
 * activity in the period, "Not recorded" last, then a totals row. Wide table: it scrolls
 * sideways inside the panel on a phone.
 */
export function StaffSalesPanel({ report, loading, error }: Props) {
  const cur = report?.currency_code || tenantCurrency();
  const money = (amount: string) => formatCurrency(amount, cur);
  const rows = report ? orderStaffRows(report.rows) : [];

  return (
    <section className="panel" style={{ marginTop: "1rem" }} aria-labelledby="staff-sales-title">
      <h2 id="staff-sales-title">Staff</h2>
      <p className="muted">
        Sales go to the person who took the order. Money collected goes to the person who
        recorded the payment.
      </p>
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
        <div className="admin-table-region">
          <span className="admin-table-hint" aria-hidden="true">
            Scroll horizontally to see all columns
          </span>
          <div className="admin-table-scroll" role="region" aria-label="Staff sales" tabIndex={0}>
            <table className="table admin-staff-table">
              <thead>
                <tr>
                  <th scope="col">Staff</th>
                  <th scope="col" className="num">Orders</th>
                  <th scope="col" className="num">Bills</th>
                  <th scope="col" className="num">Sales</th>
                  <th scope="col" className="num">Avg bill</th>
                  <th scope="col" className="num">Tips</th>
                  <th scope="col" className="num">Cash</th>
                  <th scope="col" className="num">UPI</th>
                  <th scope="col" className="num">Card</th>
                  <th scope="col" className="num">Collected</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <StaffRow key={row.user?.id ?? "not-recorded"} row={row} money={money} />
                ))}
              </tbody>
              <tfoot>
                <tr>
                  <td>Total</td>
                  <td className="num">
                    {report.totals.orders}{" "}
                    {report.totals.cancelled_orders > 0 ? (
                      <span className="admin-staff-sub">{report.totals.cancelled_orders} cancelled</span>
                    ) : null}
                  </td>
                  <td className="num">{report.totals.bills}</td>
                  <td className="num">{money(report.totals.sales_total)}</td>
                  <td className="num">{money(avgBill(report.totals.sales_total, report.totals.bills))}</td>
                  <td className="num">{money(report.totals.tips)}</td>
                  <td className="num">{money(report.totals.collected.cash)}</td>
                  <td className="num">{money(report.totals.collected.upi)}</td>
                  <td className="num">{money(report.totals.collected.card)}</td>
                  <td className="num">{money(report.totals.collected_total)}</td>
                </tr>
              </tfoot>
            </table>
          </div>
        </div>
      ) : null}
    </section>
  );
}

function StaffRow({ row, money }: { row: StaffSalesRow; money: (amount: string) => string }) {
  const user = row.user;
  return (
    <tr className={user ? undefined : "admin-staff-unrecorded"}>
      <td>
        <span className="admin-staff-name">{staffRowName(row)}</span>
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
      </td>
      <td className="num">
        {row.orders}{" "}
        {row.cancelled_orders > 0 ? (
          <span className="admin-staff-sub">{row.cancelled_orders} cancelled</span>
        ) : null}
      </td>
      <td className="num">{row.bills}</td>
      <td className="num">{money(row.sales_total)}</td>
      <td className="num">{money(row.avg_bill)}</td>
      <td className="num">{money(row.tips)}</td>
      <td className="num">{money(row.collected.cash)}</td>
      <td className="num">{money(row.collected.upi)}</td>
      <td className="num">{money(row.collected.card)}</td>
      <td className="num">{money(row.collected_total)}</td>
    </tr>
  );
}
