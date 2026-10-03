"use client";

import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { AdminAction, AdminActionLink } from "@/components/admin/AdminAction";
import { OpsShell } from "@/components/admin/OpsShell";
import { PlanModulesPanel } from "@/components/admin/PlanModulesPanel";
import { api, ApiError } from "@/lib/admin/api";
import {
  DEFAULT_TRIAL_DAYS,
  PRESETS,
  presetLabel,
  type ModuleKey,
} from "@/lib/admin/planModules";
import { setSession as setAdminSession } from "@/lib/admin/session";
import { formatDateTime } from "@/lib/datetime";
import { setSession as setKdsSession } from "@/lib/kds/session";
import { setSession as setPosSession } from "@/lib/pos/session";
import { redirectToTenantApp, tenantOrigin } from "@/lib/tenantHost";
import {
  consumeCreatedLogin,
  copyText,
  formatShopShareMessage,
  opsApi,
  shopHost,
  shopLoginUrl,
  whatsappShareUrl,
  type OpsCreated,
  type OpsCreatedLogin,
  type OpsPreviewSession,
  type OpsPreviewSurface,
  type OpsShop,
} from "@/lib/admin/opsShops";

const SHOP_STATUSES = ["trial", "active", "expired", "suspended"] as const;

function CredRow({
  label,
  value,
  onCopied,
}: {
  label: string;
  value: string;
  onCopied: (label: string) => void;
}) {
  return (
    <div className="cred-row">
      <dt>{label}</dt>
      <dd>
        <code>{value}</code>
        <AdminAction
          type="button"
          className="btn btn-ghost"
          icon="copy"
          label={`Copy ${label}`}
          onClick={() => {
            void copyText(value).then((ok) => {
              if (ok) onCopied(label);
            });
          }}
        />
      </dd>
    </div>
  );
}

export default function OpsShopDetailPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const shopId = params.id;
  const [shop, setShop] = useState<OpsShop | null>(null);
  const [modules, setModules] = useState<Set<ModuleKey>>(new Set());
  const [trialDays, setTrialDays] = useState(String(DEFAULT_TRIAL_DAYS));
  const [editName, setEditName] = useState("");
  const [editSlug, setEditSlug] = useState("");
  const [editUsername, setEditUsername] = useState("");
  const [editEmail, setEditEmail] = useState("");
  const [editStatus, setEditStatus] = useState("trial");
  const [createdLogin, setCreatedLogin] = useState<OpsCreatedLogin | null>(null);
  const [seedNote, setSeedNote] = useState<OpsCreated["seed"] | null>(null);
  const [clearedNote, setClearedNote] = useState<OpsCreated["cleared"] | null>(
    null,
  );
  const [copyNote, setCopyNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  function applyShop(row: OpsShop) {
    setShop(row);
    const keys = (row.features || []) as ModuleKey[];
    setModules(new Set(keys.length ? keys : PRESETS.small));
    setTrialDays(String(row.days_left ?? row.trial_days ?? DEFAULT_TRIAL_DAYS));
    setEditName(row.name);
    setEditSlug(row.slug);
    setEditUsername(row.owner_username || row.slug);
    setEditEmail(row.owner_email || "");
    setEditStatus(row.status || "trial");
  }

  const load = useCallback(async () => {
    try {
      const rows = await api<OpsShop[]>("/ops/tenants/", opsApi);
      const row = rows.find((s) => s.id === shopId) || null;
      if (!row) {
        setError("Shop not found");
        setShop(null);
        return;
      }
      applyShop(row);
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

  function flashCopied(what: string) {
    setCopyNote(`Copied ${what}`);
    window.setTimeout(() => setCopyNote(null), 2000);
  }

  async function saveShopDetails() {
    if (!shop) return;
    setBusy(true);
    setError(null);
    try {
      const body: Record<string, unknown> = {
        name: editName.trim(),
        slug: editSlug.trim().toLowerCase(),
        owner_username: editUsername.trim().toLowerCase(),
        owner_email: editEmail.trim().toLowerCase(),
        status: editStatus,
      };
      const updated = await api<OpsShop>(`/ops/tenants/${shop.id}/`, {
        method: "PATCH",
        ...opsApi,
        body,
      });
      applyShop(updated);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save details");
    } finally {
      setBusy(false);
    }
  }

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
      applyShop(updated);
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
      `New password for ${shop.owner_username || shop.slug} (blank = generate)`,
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

  async function openShopPreview(surface: OpsPreviewSurface) {
    if (!shop) return;
    // Open immediately so popup blockers allow the preview tab.
    const tab = window.open("about:blank", "_blank");
    setBusy(true);
    setError(null);
    try {
      const data = await api<OpsPreviewSession>(
        `/ops/tenants/${shop.id}/preview/`,
        {
          method: "POST",
          ...opsApi,
          body: { surface },
        },
      );
      const handoff = {
        slug: data.slug,
        token: data.token,
        user: data.user,
      };
      if (
        redirectToTenantApp(data.slug, data.path, handoff, {
          newTab: true,
          target: tab,
        })
      ) {
        return;
      }
      let localPath = "/kds/board";
      if (surface === "admin") {
        setAdminSession(data.slug, data.token, data.user);
        localPath = "/admin";
      } else if (surface === "pos") {
        setPosSession(data.slug, data.token, data.user);
        localPath = "/pos/floor";
      } else {
        setKdsSession(data.slug, data.token, data.user);
      }
      const href = `${window.location.origin}${localPath}`;
      if (tab && !tab.closed) {
        tab.location.href = href;
      } else {
        window.open(href, "_blank", "noopener,noreferrer");
      }
    } catch (err) {
      if (tab && !tab.closed) tab.close();
      setError(
        err instanceof ApiError ? err.message : "Could not open shop preview",
      );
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

  const host = shopHost(editSlug.trim().toLowerCase() || shop.slug, shop);
  const tenantAdminOrigin = tenantOrigin(shop.slug);
  const ownerLoginHref = tenantAdminOrigin
    ? `${tenantAdminOrigin}/admin/login?username=${encodeURIComponent(shop.owner_username || "")}`
    : `/admin/login?slug=${encodeURIComponent(shop.slug)}&username=${encodeURIComponent(shop.owner_username || "")}`;

  const shareUsername =
    createdLogin?.username || shop.owner_username || shop.slug;
  const sharePassword = createdLogin?.password || null;
  const shareCreds = {
    shopName: shop.name,
    shopCode: shop.slug,
    username: shareUsername,
    password: sharePassword,
    email: shop.owner_email || createdLogin?.email || null,
    ...shopHost(shop.slug, shop),
  };
  const shareMessage = formatShopShareMessage(shareCreds);
  const loginUrl = shopLoginUrl(shop.slug, shop);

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
      {copyNote ? <p className="muted">{copyNote}</p> : null}

      <section className="panel" style={{ marginTop: "1rem" }}>
        <div className="admin-panel-head">
          <h2>{shop.name}</h2>
          <div className="admin-panel-actions">
            <AdminAction
              type="button"
              className="btn btn-primary"
              icon="restaurant"
              label="Preview as admin"
              showLabel
              disabled={busy}
              onClick={() => void openShopPreview("admin")}
            />
            <AdminAction
              type="button"
              className="btn btn-secondary"
              icon="menu"
              label="Preview POS"
              showLabel
              disabled={busy}
              onClick={() => void openShopPreview("pos")}
            />
            <AdminAction
              type="button"
              className="btn btn-secondary"
              icon="overview"
              label="Preview KDS"
              showLabel
              disabled={busy}
              onClick={() => void openShopPreview("kds")}
            />
            <a
              className="btn btn-ghost admin-action admin-action-labeled"
              href={ownerLoginHref}
              target="_blank"
              rel="noopener noreferrer"
            >
              Manual login page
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
              className="btn btn-ghost"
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
          <p className="muted">
            <code>{shop.slug}</code> · {presetLabel(shop.preset)}
            {shop.days_left != null ? ` · ${shop.days_left}d trial left` : ""}
            {" · "}
            Preview opens in a new tab as a real staff user (no password).
          </p>
        </div>
      </section>

      <section className="panel" style={{ marginTop: "1rem" }}>
        <div className="admin-panel-head">
          <h2>Shop details</h2>
          <AdminAction
            type="button"
            className="btn btn-primary"
            icon="save"
            label={busy ? "Saving…" : "Save details"}
            showLabel
            disabled={busy}
            onClick={() => void saveShopDetails()}
          />
          <p className="muted">
            Edit name, shop code / subdomain, owner username, optional email, and
            status. Shop code and username are usually the same for easy client
            sharing.
          </p>
        </div>
        <div className="form-row">
          <div className="field">
            <label htmlFor="edit-shop-name">Shop name</label>
            <input
              id="edit-shop-name"
              value={editName}
              onChange={(e) => setEditName(e.target.value)}
              required
            />
          </div>
          <div className="field">
            <label htmlFor="edit-shop-slug">Shop code / subdomain</label>
            <input
              id="edit-shop-slug"
              value={editSlug}
              onChange={(e) => {
                const next = e.target.value;
                setEditSlug(next);
                if (
                  !editUsername ||
                  editUsername === shop.slug ||
                  editUsername === editSlug
                ) {
                  setEditUsername(next.toLowerCase());
                }
              }}
              autoComplete="off"
              required
            />
          </div>
        </div>
        <div className="form-row">
          <div className="field">
            <label htmlFor="edit-shop-url">Shop URL</label>
            <input id="edit-shop-url" value={host.url} readOnly />
          </div>
          <div className="field">
            <label htmlFor="edit-shop-status">Status</label>
            <select
              id="edit-shop-status"
              value={editStatus}
              onChange={(e) => setEditStatus(e.target.value)}
            >
              {SHOP_STATUSES.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
          </div>
        </div>
        <div className="form-row">
          <div className="field">
            <label htmlFor="edit-owner-username">Owner username</label>
            <input
              id="edit-owner-username"
              value={editUsername}
              onChange={(e) => setEditUsername(e.target.value)}
              autoComplete="off"
              required
            />
          </div>
          <div className="field">
            <label htmlFor="edit-owner-email">Owner email (optional)</label>
            <input
              id="edit-owner-email"
              type="email"
              value={editEmail}
              onChange={(e) => setEditEmail(e.target.value)}
              placeholder="Not required — leave blank"
              autoComplete="off"
            />
          </div>
        </div>
        {shop.trial_ends_at ? (
          <p className="muted" style={{ margin: 0 }}>
            Trial ends {formatDateTime(shop.trial_ends_at)}
          </p>
        ) : null}
      </section>

      <section className="panel" style={{ marginTop: "1rem" }}>
        <div className="admin-panel-head">
          <h2>Share login with client</h2>
          <div className="admin-panel-actions">
            <AdminAction
              type="button"
              className="btn btn-primary"
              icon="copy"
              label="Copy all"
              showLabel
              onClick={() => {
                void copyText(shareMessage).then((ok) => {
                  if (ok) flashCopied("login message");
                });
              }}
            />
            <a
              className="btn btn-secondary admin-action admin-action-labeled"
              href={whatsappShareUrl(shareMessage)}
              target="_blank"
              rel="noopener noreferrer"
            >
              Send WhatsApp
            </a>
            <AdminAction
              type="button"
              className="btn btn-ghost"
              icon="key"
              label={sharePassword ? "Reset password again" : "Generate password"}
              showLabel
              disabled={busy}
              onClick={() => void resetPassword()}
            />
          </div>
          <p className="muted">
            Copy one line or the full block. WhatsApp opens with link, shop code,
            username, and password ready to send.
            {!sharePassword
              ? " Generate or reset a password first to include it."
              : " Password is shown once — copy it, do not retype."}
          </p>
        </div>
        <dl className="cred-list">
          <CredRow
            label="Link"
            value={loginUrl}
            onCopied={flashCopied}
          />
          <CredRow
            label="Shop code"
            value={shop.slug}
            onCopied={flashCopied}
          />
          <CredRow
            label="Username"
            value={shareUsername}
            onCopied={flashCopied}
          />
          {sharePassword ? (
            <CredRow
              label="Password"
              value={sharePassword}
              onCopied={flashCopied}
            />
          ) : null}
          {shop.owner_email ? (
            <CredRow
              label="Email"
              value={shop.owner_email}
              onCopied={flashCopied}
            />
          ) : null}
        </dl>
        <pre className="cred-share-preview">{shareMessage}</pre>
      </section>

      <section className="panel" style={{ marginTop: "1rem" }}>
        <div className="admin-panel-head">
          <h2>Modules & trial</h2>
          <AdminAction
            type="button"
            className="btn btn-primary"
            icon="save"
            label={busy ? "Saving…" : "Save modules"}
            showLabel
            disabled={busy}
            onClick={() => void saveModulesAndTrial()}
          />
          <p className="muted">
            Toggle modules on or off for this shop. Save applies features and trial
            length.
          </p>
        </div>
        <div className="field" style={{ maxWidth: "12rem" }}>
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
      </section>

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
    </OpsShell>
  );
}
