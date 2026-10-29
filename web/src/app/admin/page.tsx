"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { AdminAction, AdminActionLink } from "@/components/admin/AdminAction";
import { ShopDashboard } from "@/components/admin/ShopDashboard";
import { api, ApiError } from "@/lib/admin/api";
import { useAdminSession } from "@/lib/admin/useAdminSession";
import { useTenantFeatures } from "@/lib/admin/useTenantFeatures";
import { APP_MODULE, featuresForAdminPath } from "@/lib/planGates";

type OnboardingStep = {
  key: string;
  title: string;
  done: boolean;
  optional: boolean;
  href: string;
  hint: string;
};

type OnboardingStatus = {
  show: boolean;
  dismissed: boolean;
  all_required_done: boolean;
  completed_required: number;
  total_required: number;
  trial_status: string;
  trial_ends_at: string | null;
  days_left: number | null;
  steps: OnboardingStep[];
};

export default function AdminHomePage() {
  const router = useRouter();
  const session = useAdminSession();
  const tenantFeatures = useTenantFeatures(session.ready && !!session.token);
  const [status, setStatus] = useState<OnboardingStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const tablesEnabled = tenantFeatures.has("tables.floor");
  const menuEnabled = tenantFeatures.has("catalog.menu");
  const posEnabled = tenantFeatures.has(APP_MODULE.pos);
  /** A setup step links only to a page that is switched on (plan-modules.md § UI gating). */
  const pageOn = (href: string) => featuresForAdminPath(href).every((k) => tenantFeatures.has(k));

  const load = useCallback(async () => {
    try {
      const data = await api<OnboardingStatus>("/onboarding/");
      setStatus(data);
      setError(null);
      if (data.all_required_done || data.dismissed) {
        router.replace("/admin/dashboard");
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/admin/login");
        return;
      }
      setError(err instanceof ApiError ? err.message : "Load failed");
    }
  }, [router]);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/admin/login");
      return;
    }
    void load();
  }, [load, router, session.ready, session.token]);

  async function dismiss() {
    setBusy(true);
    try {
      await api<OnboardingStatus>("/onboarding/dismiss/", {
        method: "POST",
        body: {},
      });
      router.replace("/admin/dashboard");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Dismiss failed");
    } finally {
      setBusy(false);
    }
  }

  // While redirecting after setup, avoid flashing checklist.
  if (status && (status.all_required_done || status.dismissed)) {
    return (
      <>
        <ShopDashboard
          trial={{
            trial_status: status.trial_status,
            days_left: status.days_left,
          }}
        />
      </>
    );
  }

  return (
    <>
      {error ? <div className="error">{error}</div> : null}

      {!status ? (
        <p className="muted">Loading…</p>
      ) : (
        <>
          <p className="muted">
            Finish setup to unlock the shop dashboard with sales, floor, and
            recent bills.
          </p>

          <section className="panel" style={{ marginTop: "1rem" }}>
            <div className="admin-panel-head">
              <div>
                <h2 style={{ margin: 0 }}>
                  Setup · {status.completed_required}/{status.total_required}
                </h2>
                <p className="muted" style={{ margin: "0.35rem 0 0" }}>
                  Status: {status.trial_status}
                  {status.days_left != null
                    ? ` · ${status.days_left} day(s) left on trial`
                    : ""}
                </p>
              </div>
              <div className="admin-panel-actions">
                <AdminAction
                  type="button"
                  className="btn btn-ghost"
                  disabled={busy}
                  onClick={() => void dismiss()}
                  icon="reports"
                  label="Skip to dashboard"
                  showLabel
                />
                {tablesEnabled ? (
                  <AdminActionLink
                    href="/admin/tables"
                    className="btn btn-primary"
                    icon="arrow"
                    label="Go to tables"
                    showLabel
                  />
                ) : menuEnabled ? (
                  <AdminActionLink
                    href="/admin/menu"
                    className="btn btn-primary"
                    icon="arrow"
                    label="Go to menu"
                    showLabel
                  />
                ) : null}
              </div>
            </div>
          </section>

          {status.show ? (
            <section className="panel" style={{ marginTop: "1rem" }}>
              <h2>Steps</h2>
              <ul className="lines" style={{ marginTop: "0.75rem" }}>
                {status.steps.map((step) => (
                  <li
                    key={step.key}
                    style={{
                      flexDirection: "column",
                      alignItems: "stretch",
                      gap: "0.25rem",
                    }}
                  >
                    <div
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        gap: "0.75rem",
                        flexWrap: "wrap",
                      }}
                    >
                      <span>
                        <strong>
                          {step.done ? "✓" : "○"} {step.title}
                        </strong>
                        {step.optional ? (
                          <span className="muted"> · optional</span>
                        ) : null}
                      </span>
                      {step.href && pageOn(`/admin${step.href}`) ? (
                        <AdminActionLink
                          href={`/admin${step.href}`}
                          icon="arrow"
                          label={`${step.done ? "Open" : "Set up"} ${step.title}`}
                        />
                      ) : step.href ? (
                        <span className="muted" style={{ fontSize: "0.9rem" }}>
                          Turned off for this shop
                        </span>
                      ) : posEnabled ? (
                        <span className="muted" style={{ fontSize: "0.9rem" }}>
                          Use POS (/pos)
                        </span>
                      ) : (
                        <span className="muted" style={{ fontSize: "0.9rem" }}>
                          POS not on this plan
                        </span>
                      )}
                    </div>
                    <span className="muted" style={{ fontSize: "0.85rem" }}>
                      {step.hint}
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          ) : null}
        </>
      )}
    </>
  );
}
