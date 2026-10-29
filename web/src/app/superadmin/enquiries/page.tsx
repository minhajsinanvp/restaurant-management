"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { AdminListSkeleton } from "@/components/admin/AdminListSkeleton";
import { api, ApiError } from "@/lib/admin/api";
import { useRememberedRefresh } from "@/lib/admin/rememberedGets";
import { formatDateTime } from "@/lib/datetime";
import {
  ENQUIRY_STATUSES,
  ENQUIRY_STATUS_META,
  opsApi,
  type OpsEnquiry,
} from "@/lib/admin/opsShops";

export default function OpsEnquiriesPage() {
  const router = useRouter();
  const [enquiries, setEnquiries] = useState<OpsEnquiry[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [savingId, setSavingId] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const leads = await api<OpsEnquiry[]>("/ops/enquiries/", { ...opsApi, remember: true });
      setEnquiries(leads);
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load enquiries");
    }
    setLoaded(true);
  }, []);

  useRememberedRefresh(load);

  useEffect(() => {
    void load();
  }, [load]);

  async function setEnquiryStatus(
    row: OpsEnquiry,
    status: OpsEnquiry["status"],
  ) {
    if (row.status === status || savingId) return;
    setSavingId(row.id);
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
      setSavingId(null);
    }
  }

  return (
    <>
      <section className="panel">
        <div className="admin-panel-head">
          <h2>Shop enquiries</h2>
          <p className="muted">
            Submitted when someone opens a cafe subdomain that is not provisioned yet.
          </p>
        </div>
        {error ? <div className="error">{error}</div> : null}
        {!loaded ? (
          <AdminListSkeleton />
        ) : enquiries.length === 0 ? (
          <AdminEmptyState
            icon="mail"
            title="No enquiries yet"
            description="New leads will show up here when someone requests a shop."
          />
        ) : (
          <div className="admin-card-grid" role="list" aria-label="Enquiries">
            {enquiries.map((row) => {
              const meta = ENQUIRY_STATUS_META[row.status];
              const rowBusy = savingId === row.id;
              return (
                <article key={row.id} className="admin-entity-card" role="listitem">
                  <div className="admin-entity-card-top">
                    <span className="admin-entity-card-icon" aria-hidden="true">
                      {(row.business_name || "E").slice(0, 1).toUpperCase()}
                    </span>
                    <span className="admin-status" data-status={meta.tone}>
                      {meta.label}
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
                  <div className="admin-entity-card-actions enquiry-card-actions">
                    <div
                      className="enquiry-status-picker"
                      role="group"
                      aria-label={`Status for ${row.business_name}`}
                    >
                      {ENQUIRY_STATUSES.map((status) => {
                        const option = ENQUIRY_STATUS_META[status];
                        const selected = row.status === status;
                        return (
                          <button
                            key={status}
                            type="button"
                            className={`enquiry-status-option${selected ? " is-selected" : ""}`}
                            data-status={option.tone}
                            aria-pressed={selected}
                            disabled={rowBusy || Boolean(savingId)}
                            onClick={() => void setEnquiryStatus(row, status)}
                          >
                            {option.label}
                          </button>
                        );
                      })}
                    </div>
                    <AdminAction
                      type="button"
                      className="btn btn-primary"
                      icon="plus"
                      label="Create shop"
                      showLabel
                      disabled={Boolean(savingId)}
                      onClick={() =>
                        router.push(
                          `/superadmin/shops/new?name=${encodeURIComponent(row.business_name)}&slug=${encodeURIComponent(row.requested_slug)}&email=${encodeURIComponent(row.email || "")}`,
                        )
                      }
                    />
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </section>
    </>
  );
}
