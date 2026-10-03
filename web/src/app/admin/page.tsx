"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { AdminAction, AdminActionLink } from "@/components/admin/AdminAction";
import { AdminShell } from "@/components/admin/AdminShell";
import { api, ApiError } from "@/lib/admin/api";
import { useAdminSession } from "@/lib/admin/useAdminSession";
import { useTenantFeatures } from "@/lib/admin/useTenantFeatures";
import { APP_MODULE } from "@/lib/planGates";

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

export default function SetupHomePage() {
  const router = useRouter();
  const session = useAdminSession();
  const tenantFeatures = useTenantFeatures(session.ready && !!session.token);
  const [status, setStatus] = useState<OnboardingStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const tablesEnabled = tenantFeatures.has("tables.floor");
  const posEnabled = tenantFeatures.has(APP_MODULE.pos);
  const kdsEnabled = tenantFeatures.has(APP_MODULE.kds);

  const load = useCallback(async () => {
    try {
      const data = await api<OnboardingStatus>("/onboarding/");
      setStatus(data);
      setError(null);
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
      const data = await api<OnboardingStatus>("/onboarding/dismiss/", {
        method: "POST",
        body: {},
      });
      setStatus(data);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Dismiss failed");
    } finally {
      setBusy(false);
    }
  }

  async function restore() {
    setBusy(true);
    try {
      const data = await api<OnboardingStatus>("/onboarding/restore/", {
        method: "POST",
        body: {},
      });
      setStatus(data);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Restore failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <AdminShell>

      <p className="muted">
        Get your shop ready for the first sale. Steps update automatically as you
        work.
      </p>
      {error ? <div className="error">{error}</div> : null}

      {!status ? (
        <p className="muted">Loading…</p>
      ) : (
        <>
          <section className="panel" style={{ marginTop: "1rem" }}>
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                gap: "1rem",
                flexWrap: "wrap",
                alignItems: "baseline",
              }}
            >
              <div>
                <h2 style={{ margin: 0 }}>
                  {status.all_required_done
                    ? "Shop is ready"
                    : `Checklist · ${status.completed_required}/${status.total_required}`}
                </h2>
                <p className="muted" style={{ margin: "0.35rem 0 0" }}>
                  Status: {status.trial_status}
                  {status.days_left != null
                    ? ` · ${status.days_left} day(s) left on trial`
                    : ""}
                </p>
              </div>
              <div style={{ display: "flex", gap: "0.5rem" }}>
                {status.dismissed ? (
                  <AdminAction
                    type="button"
                    className="btn btn-secondary"
                    disabled={busy}
                    onClick={() => void restore()}
                    icon="refresh"
                    label="Show setup again"
                  />
                ) : (
                  <AdminAction
                    type="button"
                    className="btn btn-ghost"
                    disabled={busy}
                    onClick={() => void dismiss()}
                    icon="close"
                    label="Dismiss"
                  />
                )}
                {tablesEnabled ? (
                  <AdminActionLink
                    href="/admin/tables"
                    className="btn btn-primary"
                    icon="arrow"
                    label="Go to tables"
                  />
                ) : (
                  <AdminActionLink
                    href="/admin/menu"
                    className="btn btn-primary"
                    icon="arrow"
                    label="Go to menu"
                  />
                )}
              </div>
            </div>
          </section>

          {status.show || status.dismissed ? (
            <section className="panel" style={{ marginTop: "1rem" }}>
              <h2>Steps</h2>
              {!status.show && status.dismissed ? (
                <p className="muted">Checklist hidden — restore to see progress.</p>
              ) : null}
              <ul className="lines" style={{ marginTop: "0.75rem" }}>
                {status.steps.map((step) => (
                  <li
                    key={step.key}
                    style={{
                      flexDirection: "column",
                      alignItems: "stretch",
                      gap: "0.25rem",
                      opacity: status.show ? 1 : 0.55,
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
                      {step.href ? (
                        <AdminActionLink href={`/admin${step.href}`} icon="arrow" label={`${step.done ? "Open" : "Set up"} ${step.title}`} />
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

          <section className="panel" style={{ marginTop: "1rem" }}>
            <h2>Quick links</h2>
            <p className="muted" style={{ display: "flex", flexWrap: "wrap", gap: "0.5rem" }}>
              <Link href="/admin/menu">Menu</Link>
              <Link href="/admin/staff">Staff</Link>
              <Link href="/admin/inventory">Inventory</Link>
              <Link href="/admin/reports">Reports</Link>
              {posEnabled ? <Link href="/pos/login">POS</Link> : null}
              {kdsEnabled ? <Link href="/kds/login">KDS</Link> : null}
            </p>
          </section>
        </>
      )}
    </AdminShell>
  );
}
