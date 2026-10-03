"use client";

import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { AdminAction, AdminActionLink } from "@/components/admin/AdminAction";
import { AdminDrawer } from "@/components/admin/AdminDrawer";
import { OpsShell } from "@/components/admin/OpsShell";
import { PlanModulesPanel } from "@/components/admin/PlanModulesPanel";
import { api, ApiError } from "@/lib/admin/api";
import {
  DEFAULT_TRIAL_DAYS,
  PRESETS,
  presetLabel,
  type ModuleKey,
} from "@/lib/admin/planModules";
import { formatDateTime } from "@/lib/datetime";
import { tenantOrigin } from "@/lib/tenantHost";
import {
  consumeCreatedLogin,
  opsApi,
  shopHost,
  type OpsCreated,
  type OpsCreatedLogin,
  type OpsShop,
} from "@/lib/admin/opsShops";

export default function OpsShopDetailPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const shopId = params.id;
  const [shop, setShop] = useState<OpsShop | null>(null);
  const [modules, setModules] = useState<Set<ModuleKey>>(new Set());
  const [trialDays, setTrialDays] = useState(String(DEFAULT_TRIAL_DAYS));
  const [modulesOpen, setModulesOpen] = useState(false);
  const [createdLogin, setCreatedLogin] = useState<OpsCreatedLogin | null>(null);
  const [seedNote, setSeedNote] = useState<OpsCreated["seed"] | null>(null);
  const [clearedNote, setClearedNote] = useState<OpsCreated["cleared"] | null>(
    null,
  );
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const rows = await api<OpsShop[]>("/ops/tenants/", opsApi);
      const row = rows.find((s) => s.id === shopId) || null;
      if (!row) {
        setError("Shop not found");
        setShop(null);
        return;
      }
      setShop(row);
      const keys = (row.features || []) as ModuleKey[];
      setModules(new Set(keys.length ? keys : PRESETS.small));
      setTrialDays(String(row.days_left ?? row.trial_days ?? DEFAULT_TRIAL_DAYS));
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load shop");
    }
  }, [shopId]);

  useEffect(() => {
    const stashed = consumeCreatedLogin();
    if (stashed) setCreatedLogin(stashed);
    void load();
  }, [load]);

  async function saveModulesAndTrial() {
    if (!shop) return;
    setBusy(true);
    setError(null);
    try {
      const days = Number.parseInt(trialDays, 10);
      if (!Number.isFinite(days) || days < 1 || days > 365) {
        throw new ApiError(
          400,
          "validation_error",
          "Trial days must be between 1 and 365",
        );
      }
      await api(`/ops/tenants/${shop.id}/features/`, {
        method: "PATCH",
        ...opsApi,
        body: { features: [...modules] },
      });
      const updated = await api<OpsShop>(`/ops/tenants/${shop.id}/`, {
        method: "PATCH",
        ...opsApi,
        body: { trial_days: days },
      });
      setShop(updated);
      setModules(new Set((updated.features || []) as ModuleKey[]));
      setTrialDays(
        String(updated.days_left ?? updated.trial_days ?? DEFAULT_TRIAL_DAYS),
      );
      setModulesOpen(false);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save");
    } finally {
      setBusy(false);
    }
  }

  async function loadDemo() {
    if (!shop) return;
    setBusy(true);
    setError(null);
    try {
      const data = await api<{ seed: OpsCreated["seed"] }>(
        `/ops/tenants/${shop.id}/seed/`,
        { method: "POST", ...opsApi, body: {} },
      );
      setSeedNote(data.seed || null);
      setClearedNote(null);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Seed failed");
    } finally {
      setBusy(false);
    }
  }

  async function clearDemo() {
    if (!shop) return;
    if (
      !window.confirm(
        `Clear Kerala demo on ${shop.name} (${shop.slug})?\n\nRemoves demo categories, menu items, recipes, tables, stock, supplier, and cashier/kitchen/waiter. Owner login stays.`,
      )
    ) {
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const data = await api<{ cleared: NonNullable<OpsCreated["cleared"]> }>(
        `/ops/tenants/${shop.id}/clear-demo/`,
        { method: "POST", ...opsApi, body: {} },
      );
      setClearedNote(data.cleared);
      setSeedNote(null);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Clear demo failed");
    } finally {
      setBusy(false);
    }
  }

  async function resetPassword() {
    if (!shop) return;
    const next = window.prompt(
      `New password for ${shop.owner_username || shop.owner_email || shop.slug} (blank = generate)`,
    );
    if (next === null) return;
    setBusy(true);
    setError(null);
    try {
      const data = await api<{ login: OpsCreatedLogin }>(
        `/ops/tenants/${shop.id}/owner-password/`,
        {
          method: "POST",
          ...opsApi,
          body: next.trim() ? { password: next.trim() } : {},
        },
      );
      setCreatedLogin(data.login);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Reset failed");
    } finally {
      setBusy(false);
    }
  }

  if (!shop && !error) {
    return (
      <OpsShell>
        <p className="muted">Loading shop…</p>
      </OpsShell>
    );
  }

  if (!shop) {
    return (
      <OpsShell>
        <div className="error">{error || "Shop not found"}</div>
        <AdminAction
          type="button"
          className="btn btn-ghost"
          icon="back"
          label="Back to shops"
          showLabel
          onClick={() => router.push("/superadmin/shops")}
        />
      </OpsShell>
    );
  }

  const host = shopHost(shop.slug, shop);
  const tenantAdminOrigin = tenantOrigin(shop.slug);
  const ownerLoginHref = tenantAdminOrigin
    ? `${tenantAdminOrigin}/admin/login?username=${encodeURIComponent(shop.owner_username || shop.owner_email || "")}`
    : `/admin/login?slug=${encodeURIComponent(shop.slug)}&username=${encodeURIComponent(shop.owner_username || shop.owner_email || "")}`;
  const createdHost = createdLogin
    ? shopHost(createdLogin.shop_code, createdLogin)
    : null;

  return (
    <OpsShell>
      <AdminAction
        type="button"
        className="btn btn-ghost"
        icon="back"
        label="All shops"
        showLabel
        onClick={() => router.push("/superadmin/shops")}
      />
      {error ? <div className="error">{error}</div> : null}

      <section className="panel" style={{ marginTop: "1rem" }}>
        <div className="admin-panel-head">
          <h2>{shop.name}</h2>
          <AdminAction
            type="button"
            className="btn btn-primary"
            icon="settings"
            label="Modules & trial"
            showLabel
            disabled={busy}
            onClick={() => setModulesOpen(true)}
          />
          <p className="muted">
            <code>{shop.slug}</code> · {presetLabel(shop.preset)}
            {shop.days_left != null ? ` · ${shop.days_left}d trial left` : ""}
          </p>
        </div>

        <div className="admin-card-grid" role="list" aria-label="Shop details">
          <article className="admin-entity-card" role="listitem">
            <div className="admin-entity-card-top">
              <span className="admin-entity-card-icon" aria-hidden="true">
                {shop.name.slice(0, 1).toUpperCase()}
              </span>
              <span
                className="admin-status"
                data-status={
                  shop.status === "active" || shop.status === "trial"
                    ? "active"
                    : "off"
                }
              >
                {shop.status}
              </span>
            </div>
            <div className="admin-entity-card-body">
              <strong className="admin-entity-card-title">Shop</strong>
              <span className="admin-entity-card-subtitle">{shop.slug}</span>
              <span className="admin-entity-card-meta">{host.url}</span>
              {shop.trial_ends_at ? (
                <span className="admin-entity-card-meta">
                  Trial ends {formatDateTime(shop.trial_ends_at)}
                </span>
              ) : null}
            </div>
          </article>
          <article className="admin-entity-card" role="listitem">
            <div className="admin-entity-card-top">
              <span className="admin-entity-card-icon" aria-hidden="true">
                {(shop.owner_username || "O").slice(0, 1).toUpperCase()}
              </span>
            </div>
            <div className="admin-entity-card-body">
              <strong className="admin-entity-card-title">
                {shop.owner_username || "—"}
              </strong>
              <span className="admin-entity-card-subtitle">Owner</span>
              {shop.owner_email ? (
                <span className="admin-entity-card-meta">{shop.owner_email}</span>
              ) : null}
            </div>
          </article>
          <article className="admin-entity-card" role="listitem">
            <div className="admin-entity-card-top">
              <span className="admin-entity-card-icon" aria-hidden="true">
                M
              </span>
            </div>
            <div className="admin-entity-card-body">
              <strong className="admin-entity-card-title">
                {presetLabel(shop.preset)}
              </strong>
              <span className="admin-entity-card-subtitle">Plan modules</span>
              <span className="admin-entity-card-meta">
                {shop.features?.length ?? 0} enabled
              </span>
            </div>
          </article>
        </div>

        <div
          style={{
            marginTop: "1.25rem",
            display: "flex",
            flexWrap: "wrap",
            gap: "0.5rem",
          }}
        >
          <a className="btn btn-primary admin-action admin-action-labeled" href={ownerLoginHref}>
            Open shop admin
          </a>
          <AdminActionLink
            href="/superadmin/printer"
            icon="power"
            label="Printer tokens"
            showLabel
            className="btn btn-ghost"
          />
          <AdminAction
            type="button"
            className="btn btn-secondary"
            icon="key"
            label="Reset owner password"
            showLabel
            disabled={busy}
            onClick={() => void resetPassword()}
          />
          <AdminAction
            type="button"
            className="btn btn-ghost"
            icon="download"
            label="Load Kerala demo"
            showLabel
            disabled={busy}
            onClick={() => void loadDemo()}
          />
          <AdminAction
            type="button"
            className="btn btn-ghost"
            icon="trash"
            label="Clear Kerala demo"
            showLabel
            disabled={busy}
            onClick={() => void clearDemo()}
          />
        </div>
      </section>

      {createdLogin ? (
        <section className="panel" style={{ marginTop: "1rem" }}>
          <div className="admin-panel-head">
            <h2>Give this to the shop owner</h2>
            <p className="muted">
              Password is shown once. Copy it — do not retype (0 and O look alike).
            </p>
          </div>
          <dl className="cred-list">
            <div>
              <dt>Shop code</dt>
              <dd>
                <code>{createdLogin.shop_code}</code>
              </dd>
            </div>
            <div>
              <dt>Shop URL</dt>
              <dd>
                <code>{createdHost?.url}</code>
              </dd>
            </div>
            <div>
              <dt>Username</dt>
              <dd>
                <code>{createdLogin.username || "—"}</code>
              </dd>
            </div>
            <div>
              <dt>Email</dt>
              <dd>
                <code>{createdLogin.email}</code>
              </dd>
            </div>
            <div>
              <dt>Password</dt>
              <dd>
                <code>{createdLogin.password}</code>
              </dd>
            </div>
          </dl>
        </section>
      ) : null}

      {seedNote ? (
        <section className="panel" style={{ marginTop: "1rem" }}>
          <p className="muted" style={{ margin: 0 }}>
            Demo loaded: {seedNote.categories ?? "—"} categories,{" "}
            {seedNote.menu_items} menu items
            {seedNote.menu_variants != null
              ? ` (${seedNote.menu_variants} portion prices)`
              : ""}
            , {seedNote.stock_items ?? seedNote.stock_added} stock,{" "}
            {seedNote.tables_added} tables.
          </p>
        </section>
      ) : null}

      {clearedNote ? (
        <section className="panel" style={{ marginTop: "1rem" }}>
          <p className="muted" style={{ margin: 0 }}>
            Demo cleared: {clearedNote.categories} categories,{" "}
            {clearedNote.menu_items} menu items, {clearedNote.staff} demo staff.
          </p>
        </section>
      ) : null}

      <AdminDrawer
        open={modulesOpen}
        title="Modules & trial"
        onClose={() => setModulesOpen(false)}
        wide
      >
        <div className="field">
          <label htmlFor="edit-trial-days">Trial days (from now)</label>
          <input
            id="edit-trial-days"
            type="number"
            min={1}
            max={365}
            value={trialDays}
            onChange={(e) => setTrialDays(e.target.value)}
          />
        </div>
        <PlanModulesPanel
          enabled={modules}
          onChange={setModules}
          idPrefix="shop-mod"
        />
        <div style={{ display: "flex", gap: "0.5rem", marginTop: "1rem" }}>
          <AdminAction
            type="button"
            className="btn btn-primary"
            icon="save"
            label={busy ? "Saving…" : "Save"}
            showLabel
            disabled={busy}
            onClick={() => void saveModulesAndTrial()}
          />
          <AdminAction
            type="button"
            className="btn btn-ghost"
            icon="close"
            label="Cancel"
            showLabel
            disabled={busy}
            onClick={() => setModulesOpen(false)}
          />
        </div>
      </AdminDrawer>
    </OpsShell>
  );
}
