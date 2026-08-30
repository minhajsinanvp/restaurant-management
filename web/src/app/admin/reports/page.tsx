"use client";

import { useEffect, useState } from "react";
import { AdminGuard } from "@/components/admin/AdminGuard";
import { apiFetch } from "@/lib/api";

type Report = {
  revenue: number; order_count: number; avg_ticket: number;
  open_tables: number; print_jobs: number;
  payments_by_method: { method: string; count: number; total: number }[];
};

export default function ReportsPage() {
  const [report, setReport] = useState<Report | null>(null);

  useEffect(() => {
    apiFetch<Report>("/reports/today").then(setReport);
  }, []);

  return (
    <AdminGuard>
      <div className="page-head"><div><h1>Reports</h1><p>Today&apos;s summary</p></div></div>
      {report && (
        <>
          <div className="stat-row">
            <div className="stat"><div className="stat-label">Revenue</div><div className="stat-value">₹{report.revenue.toLocaleString("en-IN")}</div></div>
            <div className="stat"><div className="stat-label">Orders</div><div className="stat-value">{report.order_count}</div></div>
            <div className="stat"><div className="stat-label">Avg ticket</div><div className="stat-value">₹{report.avg_ticket.toLocaleString("en-IN")}</div></div>
            <div className="stat"><div className="stat-label">Open tables</div><div className="stat-value">{report.open_tables}</div></div>
          </div>
          <div className="panel">
            <strong className="section-title">Payments by method</strong>
            <table className="data-table">
              <thead><tr><th>Method</th><th>Count</th><th>Total</th></tr></thead>
              <tbody>
                {report.payments_by_method.map((p) => (
                  <tr key={p.method}><td>{p.method}</td><td>{p.count}</td><td>₹{p.total.toLocaleString("en-IN")}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </AdminGuard>
  );
}
