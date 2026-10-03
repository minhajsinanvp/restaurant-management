"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { OpsShell } from "@/components/admin/OpsShell";
import { api, ApiError } from "@/lib/admin/api";
import { formatDateTime } from "@/lib/datetime";
import {
  ENQUIRY_STATUSES,
  opsApi,
  type OpsEnquiry,
} from "@/lib/admin/opsShops";

export default function OpsEnquiriesPage() {
  const router = useRouter();
  const [enquiries, setEnquiries] = useState<OpsEnquiry[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const leads = await api<OpsEnquiry[]>("/ops/enquiries/", opsApi);
      setEnquiries(leads);
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load enquiries");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function setEnquiryStatus(
    row: OpsEnquiry,
    status: OpsEnquiry["status"],
  ) {
    setBusy(true);
    setError(null);
    try {
      const updated = await api<OpsEnquiry>(`/ops/enquiries/${row.id}/`, {
        method: "PATCH",
        ...opsApi,
        body: { status },
      });
      setEnquiries((prev) =>
        prev.map((e) => (e.id === updated.id ? updated : e)),
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not update enquiry");
    } finally {
      setBusy(false);
    }
  }

  return (
    <OpsShell>
      <section className="panel">
        <div className="admin-panel-head">
          <h2>Shop enquiries</h2>
          <p className="muted">
            Submitted when someone opens a cafe subdomain that is not provisioned yet.
          </p>
        </div>
        {error ? <div className="error">{error}</div> : null}
        {enquiries.length === 0 ? (
          <AdminEmptyState
            icon="mail"
            title="No enquiries yet"
            description="New leads will show up here when someone requests a shop."
          />
        ) : (
          <div className="admin-card-grid" role="list" aria-label="Enquiries">
            {enquiries.map((row) => (
              <article key={row.id} className="admin-entity-card" role="listitem">
                <div className="admin-entity-card-top">
                  <span className="admin-entity-card-icon" aria-hidden="true">
                    {(row.business_name || "E").slice(0, 1).toUpperCase()}
                  </span>
                  <span
                    className="admin-status"
                    data-status={row.status === "new" ? "active" : "off"}
                  >
                    {row.status}
                  </span>
                </div>
                <div className="admin-entity-card-body">
                  <strong className="admin-entity-card-title">
                    {row.business_name}
                  </strong>
                  <span className="admin-entity-card-subtitle">
                    {row.requested_slug}
                  </span>
                  <span className="admin-entity-card-meta">
                    {row.contact_name}
                    {row.phone ? ` · ${row.phone}` : ""}
                  </span>
                  {row.email ? (
                    <span className="admin-entity-card-meta">{row.email}</span>
                  ) : null}
                  {row.message ? (
                    <span className="admin-entity-card-meta">{row.message}</span>
                  ) : null}
                  <span className="admin-entity-card-meta">
                    {formatDateTime(row.created_at)}
                  </span>
                </div>
                <div className="admin-entity-card-actions">
                  <select
                    value={row.status}
                    disabled={busy}
                    aria-label={`Status for ${row.business_name}`}
                    onChange={(e) =>
                      setEnquiryStatus(
                        row,
                        e.target.value as OpsEnquiry["status"],
                      )
                    }
                  >
                    {ENQUIRY_STATUSES.map((s) => (
                      <option key={s} value={s}>
                        {s}
                      </option>
                    ))}
                  </select>
                  <AdminAction
                    type="button"
                    className="btn btn-primary"
                    icon="plus"
                    label={`Prefill create · ${row.business_name}`}
                    disabled={busy}
                    onClick={() =>
                      router.push(
                        `/superadmin/shops/new?name=${encodeURIComponent(row.business_name)}&slug=${encodeURIComponent(row.requested_slug)}&email=${encodeURIComponent(row.email || "")}`,
                      )
                    }
                  />
                </div>
              </article>
            ))}
          </div>
        )}
      </section>
    </OpsShell>
  );
}
