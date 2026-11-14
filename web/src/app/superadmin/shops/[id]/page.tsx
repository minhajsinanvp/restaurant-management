"use client";

import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

import { AdminAction, AdminActionLink } from "@/components/admin/AdminAction";
import { AdminTabs } from "@/components/admin/AdminTabs";
import { ModuleImpactSheet } from "@/components/admin/ModuleImpactSheet";
import { OpsCookTimes } from "@/components/admin/OpsCookTimes";
import { OpsManagerPin } from "@/components/admin/OpsManagerPin";
import { OpsExpenseVouchers } from "@/components/admin/OpsExpenseVouchers";
import { OpsPosScreen } from "@/components/admin/OpsPosScreen";
import { OpsShopClearData } from "@/components/admin/OpsShopClearData";
import { OpsShopReset } from "@/components/admin/OpsShopReset";
import { OpsShopPrinters } from "@/components/admin/OpsShopPrinters";
import { OpsWaiterRings } from "@/components/admin/OpsWaiterRings";
import { OpsYearlyPlan } from "@/components/admin/OpsYearlyPlan";
import { PlanModulesPanel } from "@/components/admin/PlanModulesPanel";
import { api, ApiError } from "@/lib/admin/api";
import {
  DEFAULT_TRIAL_DAYS,
  blockersFromError,
  buildImpact,
  coreOffFromError,
  joinNames,
  moduleNames,
  sameModules,
  shopModulesLabel,
  type ModuleBlocker,
  type ModulePreview,
} from "@/lib/admin/planModules";
import { shopActivityHref } from "@/lib/admin/opsActivity";
import { previewShopModules, useModuleCatalog } from "@/lib/admin/useModuleCatalog";
import { setSession as setAdminSession } from "@/lib/admin/session";
import { formatDateTime, todayYmd } from "@/lib/datetime";
import { setSession as setKdsSession } from "@/lib/kds/session";
import { setSession as setPosSession } from "@/lib/pos/session";
import { newHandoffBinding } from "@/lib/handoff";
import { redirectToTenantApp, tenantOrigin } from "@/lib/tenantHost";
import {
  consumeCreatedLogin,
  copyText,
  DELETE_BLOCKED_TEXT,
  demoSummaryText,
  addOneYearYmd,
  formatPlanDate,
  formatShopShareMessage,
  opsApi,
  opsTermLine,
  shopHost,
  shopLoginUrl,
  whatsappShareUrl,
  type OpsCreated,
  type OpsCreatedLogin,
  type OpsDemoCleared,
  type OpsDemoLoaded,
  type OpsDemoStatus,
  type OpsPreviewSession,
  type OpsPreviewSurface,
  type OpsShop,
} from "@/lib/admin/opsShops";
import { useConfirmDialog } from "@/lib/ui/useConfirmDialog";

const SHOP_STATUSES = ["trial", "active", "expired", "suspended"] as const;

function CredRow({
  label,
  value,
  href,
  onCopied,
}: {
  label: string;
  value: string;
  href?: string;
  onCopied: (label: string) => void;
}) {
  return (
    <div className="cred-row">
      <dt>{label}</dt>
      <dd>
        {href ? (
          <a
            className="cred-link"
            href={href}
            target="_blank"
            rel="noopener noreferrer"
          >
            <code>{value}</code>
          </a>
        ) : (
          <code>{value}</code>
        )}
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

type ShopViewTab =
  | "details"
  | "modules"
  | "printers"
  | "cook-times"
  | "manager-pin"
  | "pos-screen"
  | "waiter-rings";

/** Save summary of the Modules tab: the draft, its trial days and the server preview. */
type ModuleSave = {
  id: number;
  after: Set<string>;
  days: number | null;
  loading: boolean;
  preview: ModulePreview | null;
  error: string | null;
};

/** A refused module save (409 module_blocked / 400 core_confirm_required / other). */
type ModuleSaveError = { message: string; blockers: ModuleBlocker[]; requestId: string | null };

/** PATCH /ops/tenants/<id>/features/ answer (the GET payload plus `tenant`). */
type FeaturesSaved = {
  features?: string[];
  preset?: string;
  describe?: OpsShop["describe"];
};

const SHOP_VIEW_TABS: readonly ShopViewTab[] = [
  "details",
  "modules",
  "printers",
  "cook-times",
  "manager-pin",
  "pos-screen",
  "waiter-rings",
];

export default function OpsShopDetailPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const shopId = params.id;
  const { confirm, prompt, dialog } = useConfirmDialog();
  const [shop, setShop] = useState<OpsShop | null>(null);
  const catalogState = useModuleCatalog();
  const moduleCatalog = catalogState.catalog;
  const [modules, setModules] = useState<Set<string>>(new Set());
  const [moduleSave, setModuleSave] = useState<ModuleSave | null>(null);
  const [moduleError, setModuleError] = useState<ModuleSaveError | null>(null);
  const saveSeq = useRef(0);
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
  const [demoStatus, setDemoStatus] = useState<OpsDemoStatus | null>(null);
  const [demoNote, setDemoNote] = useState<string | null>(null);
  const [copyNote, setCopyNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [viewTab, setViewTab] = useState<ShopViewTab>("details");

  function applyShop(row: OpsShop) {
    setShop(row);
    setModules(new Set(row.features || []));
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
      try {
        setDemoStatus(await api<OpsDemoStatus>(`/ops/tenants/${row.id}/demo/`, opsApi));
      } catch {
        setDemoStatus(null); // older API: the buttons still work, without the status line
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load shop");
    }
  }, [shopId]);

  useEffect(() => {
    const stashed = consumeCreatedLogin();
    if (stashed) setCreatedLogin(stashed);
    void load();
  }, [load]);

  // Deep link from Superadmin → Printer: /superadmin/shops/<id>?tab=printers (also ?tab=cook-times)
  useEffect(() => {
    const tab = new URLSearchParams(window.location.search).get("tab") as ShopViewTab | null;
    if (tab && SHOP_VIEW_TABS.includes(tab)) setViewTab(tab);
  }, []);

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

  async function turnOnPrinters() {
    if (!shop) return;
    setBusy(true);
    setError(null);
    try {
      // Saved modules, not the Modules tab's unsaved toggles.
      await api(`/ops/tenants/${shop.id}/features/`, {
        method: "PATCH",
        ...opsApi,
        body: { features: [...new Set([...(shop.features || []), "hardware.print"])] },
      });
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not turn on Printers");
    } finally {
      setBusy(false);
    }
  }

  const loadPreview = useCallback(
    (features: string[]) => previewShopModules(shopId, features),
    [shopId],
  );

  /** Save: one summary of every module change since load, then PATCH (plan-modules.md). */
  function saveModulesAndTrial() {
    if (!shop) return;
    setError(null);
    setModuleError(null);
    // An active (paid) shop has no trial: Save sends only the module switches.
    const days = shop.status === "active" ? null : Number.parseInt(trialDays, 10);
    if (days !== null && (!Number.isFinite(days) || days < 1 || days > 365)) {
      setError("Trial days must be between 1 and 365");
      return;
    }
    const after = new Set(modules);
    if (!moduleCatalog || sameModules(shop.features || [], after)) {
      void commitSave(null, days, false);
      return;
    }
    saveSeq.current += 1;
    const id = saveSeq.current;
    setModuleSave({ id, after, days, loading: true, preview: null, error: null });
    previewShopModules(shop.id, after).then(
      (preview) => {
        if (saveSeq.current !== id) return;
        setModuleSave((cur) => (cur?.id === id ? { ...cur, loading: false, preview } : cur));
      },
      (err: unknown) => {
        if (saveSeq.current !== id) return;
        const message = err instanceof ApiError ? err.message : "Please try again.";
        setModuleSave((cur) =>
          cur?.id === id ? { ...cur, loading: false, error: message } : cur,
        );
      },
    );
  }

  function closeModuleSave() {
    saveSeq.current += 1;
    setModuleSave(null);
  }

  async function commitSave(
    features: Set<string> | null,
    days: number | null,
    confirmCoreOff: boolean,
  ) {
    if (!shop) return;
    setBusy(true);
    setError(null);
    setModuleError(null);
    try {
      if (features) {
        const saved = await api<FeaturesSaved>(`/ops/tenants/${shop.id}/features/`, {
          method: "PATCH",
          ...opsApi,
          body: {
            features: [...features],
            ...(confirmCoreOff ? { confirm_core_off: true } : {}),
          },
        });
        // Keep the saved set current even if the trial PATCH below fails.
        setShop((cur) =>
          cur
            ? {
                ...cur,
                features: Array.isArray(saved?.features) ? saved.features : [...features],
                preset: saved?.preset ?? cur.preset,
                describe: saved?.describe ?? cur.describe,
              }
            : cur,
        );
      }
      if (days !== null) {
        const updated = await api<OpsShop>(`/ops/tenants/${shop.id}/`, {
          method: "PATCH",
          ...opsApi,
          body: { trial_days: days },
        });
        applyShop(updated);
      }
    } catch (err) {
      const blockers = blockersFromError(err);
      const coreOff = coreOffFromError(err);
      const requestId = err instanceof ApiError ? err.requestId : null;
      if (blockers.length) {
        // The draft stays as it is: fix the shop, then Save again.
        setModuleError({ message: "Not saved. Stop first:", blockers, requestId });
      } else if (coreOff.length) {
        const names = moduleCatalog
          ? joinNames(moduleNames(moduleCatalog.catalog, coreOff))
          : coreOff.join(", ");
        setModuleError({
          message: `Not saved: ${names} would turn off. Press Save again and confirm.`,
          blockers: [],
          requestId,
        });
      } else {
        setError(err instanceof ApiError ? err.message : "Could not save");
      }
    } finally {
      setBusy(false);
    }
  }

  async function loadDemo() {
    if (!shop) return;
    // ops-admin.md § Full demo: setup for every module (switches stay); bills and the
    // rest of the activity only on a trial shop, once until Clear demo.
    const blocked = demoStatus?.blocked ?? null;
    const body =
      blocked === "shop_not_trial"
        ? "This shop is not on trial, so only the menu, tables, stock, supplier and cashier / kitchen / waiter logins are added. No demo bills: a live shop's bills are GST records."
        : blocked === "demo_loaded"
          ? "Demo bills and activity are already loaded. This only refreshes the menu, tables, stock, supplier and staff logins. Clear demo first to load the activity again."
          : "Adds the Kerala menu, tables, stock, supplier and cashier / kitchen / waiter logins for every module (module switches stay as they are), plus 90 days of bills, orders, kitchen times, refunds, cash days with Z reports, stock deliveries, purchase orders, transfers, reservations, clock-ins and a few live tables and kitchen tickets. Bill numbers continue from the shop's. Takes up to a minute.";
    const ok = await confirm({
      title: `Load demo on ${shop.name} (${shop.slug})?`,
      body,
      confirmLabel: "Load demo",
    });
    if (!ok) return;
    setBusy(true);
    setError(null);
    setDemoNote(blocked ? null : "Loading demo… this can take up to a minute.");
    try {
      const data = await api<OpsDemoLoaded>(`/ops/tenants/${shop.id}/demo/`, {
        method: "POST",
        ...opsApi,
        body: {},
      });
      setSeedNote(data.seed || null);
      setClearedNote(null);
      // Loaded: the "Demo loaded …" line under the shop name says what was added.
      setDemoNote(data.demo ? null : data.skipped_message || null);
      await load();
    } catch (err) {
      setDemoNote(null);
      setError(err instanceof ApiError ? err.message : "Load demo failed");
    } finally {
      setBusy(false);
    }
  }

  async function clearDemo() {
    if (!shop) return;
    const ok = await confirm({
      title: `Clear demo on ${shop.name} (${shop.slug})?`,
      body: "Deletes the demo's bills, orders, refunds, cash days, stock moves, purchase orders, transfers, reservations and clock-ins. Bills you made yourself stay. Bill numbers go back when nothing was billed after the demo. Then hides the demo menu, tables, stock, supplier and cashier / kitchen / waiter logins (signed out); Load demo brings them back. Owner login stays.",
      confirmLabel: "Clear demo data",
      danger: true,
    });
    if (!ok) return;
    setBusy(true);
    setError(null);
    try {
      const data = await api<OpsDemoCleared>(`/ops/tenants/${shop.id}/demo/clear/`, {
        method: "POST",
        ...opsApi,
        body: {},
      });
      setClearedNote(data.cleared);
      setSeedNote(null);
      const removed = data.activity.summary;
      setDemoNote(
        removed.bills || removed.orders
          ? `Demo activity deleted: ${demoSummaryText(removed)}.`
          : null,
      );
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Clear demo failed");
    } finally {
      setBusy(false);
    }
  }

  async function deleteShop() {
    if (!shop || shop.delete_blocked) return;
    const slug = shop.slug;
    const typed = await prompt({
      title: `Delete ${shop.name} permanently?`,
      body: "Removes the shop and everything in it: menu, orders, open bills, stock, tables, staff logins and print apps. This can't be undone.",
      label: `Type the shop code ${slug} to confirm`,
      placeholder: slug,
      confirmLabel: "Delete shop",
      danger: true,
      validate: (v) =>
        v.trim().toLowerCase() === slug ? null : "Type the shop code exactly.",
    });
    if (typed === null) return;
    setBusy(true);
    setDeleteError(null);
    try {
      await api(`/ops/tenants/${shop.id}/`, {
        method: "DELETE",
        ...opsApi,
        body: { confirm_slug: typed.trim() },
      });
      router.push("/superadmin/shops");
    } catch (err) {
      setDeleteError(err instanceof ApiError ? err.message : "Could not delete shop");
      setBusy(false);
      void load(); // the shop's blocker may have changed
    }
  }

  /** Issue a new owner password. Blank custom → server generates. */
  async function issueOwnerPassword(custom?: string): Promise<OpsCreatedLogin | null> {
    if (!shop) return null;
    setBusy(true);
    setError(null);
    try {
      const data = await api<{ login: OpsCreatedLogin }>(
        `/ops/tenants/${shop.id}/owner-password/`,
        {
          method: "POST",
          ...opsApi,
          body: custom?.trim() ? { password: custom.trim() } : {},
        },
      );
      setCreatedLogin(data.login);
      return data.login;
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Reset failed");
      return null;
    } finally {
      setBusy(false);
    }
  }

  async function resetPassword() {
    if (!shop) return;
    const next = await prompt({
      title: `New password for ${shop.owner_username || shop.slug}`,
      body: "Leave blank to generate one. It is shown once on this screen.",
      label: "New owner password",
      placeholder: "Blank = generate",
      confirmLabel: "Set password",
      validate: (v) =>
        v.trim() && v.trim().length < 8 ? "At least 8 characters, or leave blank to generate." : null,
    });
    if (next === null) return;
    await issueOwnerPassword(next);
  }

  /** Password is only known once after create/reset — mint one before share. */
  async function ensureShareLogin(): Promise<OpsCreatedLogin | null> {
    if (createdLogin?.password) return createdLogin;
    const ok = await confirm({
      title: "Generate a new owner password?",
      body: "No password on this screen yet (passwords are only shown once). Generate a new owner password now so the share message includes it?",
      confirmLabel: "Generate password",
    });
    if (!ok) return null;
    return issueOwnerPassword();
  }

  async function copyShareAll() {
    const login = await ensureShareLogin();
    if (!shop || !login?.password) return;
    const message = formatShopShareMessage({
      shopName: shop.name,
      shopCode: shop.slug,
      username: login.username || shop.owner_username || shop.slug,
      password: login.password,
      email: shop.owner_email || login.email || null,
      ...shopHost(shop.slug, shop),
    });
    const ok = await copyText(message);
    if (ok) flashCopied("login message");
  }

  async function sendWhatsApp() {
    const login = await ensureShareLogin();
    if (!shop || !login?.password) return;
    const message = formatShopShareMessage({
      shopName: shop.name,
      shopCode: shop.slug,
      username: login.username || shop.owner_username || shop.slug,
      password: login.password,
      email: shop.owner_email || login.email || null,
      ...shopHost(shop.slug, shop),
    });
    window.open(whatsappShareUrl(message), "_blank", "noopener,noreferrer");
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
          // Cafe subdomain previews get a one-time code bound to this browser.
          body: {
            surface,
            handoff_binding: tenantOrigin(shop.slug) ? newHandoffBinding() : undefined,
          },
        },
      );
      if (
        redirectToTenantApp(data.slug, data.path, data.handoff_code, {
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
        // The POS entry picks the home (the Floor only with Tables on).
        localPath = "/pos";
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
      <>
        <p className="muted">Loading shop…</p>
      </>
    );
  }

  if (!shop) {
    return (
      <>
        <div className="error">{error || "Shop not found"}</div>
        <AdminAction
          type="button"
          className="btn btn-ghost"
          icon="back"
          label="Back to shops"
          showLabel
          onClick={() => router.push("/superadmin/shops")}
        />
      </>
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
  const savedFeatures = new Set(shop.features || []);
  const modulesDirty = !sameModules(savedFeatures, modules);
  const term = opsTermLine(shop);
  // An active (paid) shop has no trial days (ops-admin.md § Yearly plan).
  const onPaidPlan = shop.status === "active";

  let saveSheet = null;
  if (moduleSave && moduleCatalog) {
    const impact = buildImpact(moduleCatalog, savedFeatures, moduleSave.after, moduleSave.preview, {
      serverDiff: true,
    });
    const risky = impact.coreOff.length > 0 || !!moduleSave.preview?.needs_core_confirm;
    const blocked = impact.blockers.length > 0;
    const { after, days } = moduleSave;
    saveSheet = (
      <ModuleImpactSheet
        key={moduleSave.id}
        mode="save"
        title="Save module changes?"
        catalog={moduleCatalog}
        impact={impact}
        checksShop
        checking={moduleSave.loading}
        checkError={moduleSave.error}
        confirmLabel={
          moduleSave.loading
            ? "Checking…"
            : blocked
              ? "Save blocked"
              : risky
                ? "Save anyway"
                : "Save"
        }
        danger={risky}
        confirmDisabled={moduleSave.loading || blocked}
        onConfirm={() => {
          closeModuleSave();
          void commitSave(after, days, risky);
        }}
        onCancel={closeModuleSave}
      />
    );
  }

  return (
    <>
      {dialog}
      {saveSheet}
      {error ? <div className="error">{error}</div> : null}
      {copyNote ? <p className="muted">{copyNote}</p> : null}

      <section className="panel ops-shop-toolbar">
        <div className="admin-panel-head">
          <div className="ops-shop-toolbar-title">
            <AdminAction
              type="button"
              className="btn btn-ghost"
              icon="back"
              label="All shops"
              showLabel
              onClick={() => router.push("/superadmin/shops")}
            />
            <div>
              <h2>{shop.name}</h2>
              <p className="muted ops-shop-toolbar-meta">
                <a
                  className="cred-link"
                  href={host.url}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  {host.url}
                </a>
                {" · "}
                <code>{shop.slug}</code> · {shopModulesLabel(shop)}
                {" · "}
                {shop.status}
                {" · "}
                <span className="admin-entity-card-meta" data-tone={term.tone}>
                  {term.text}
                </span>
              </p>
              {demoStatus?.demo ? (
                <p className="muted ops-shop-toolbar-meta">
                  Demo loaded {formatDateTime(demoStatus.demo.loaded_at)}
                  {demoStatus.demo.loaded_by ? ` by ${demoStatus.demo.loaded_by}` : ""}:{" "}
                  {demoSummaryText(demoStatus.demo.summary, demoStatus.demo.days)}
                </p>
              ) : null}
              {demoNote ? (
                <p className="muted ops-shop-toolbar-meta" role="status">
                  {demoNote}
                </p>
              ) : null}
            </div>
          </div>
          <div className="admin-panel-actions">
            <AdminAction
              type="button"
              className="btn btn-primary"
              icon="restaurant"
              label="Preview admin"
              showLabel
              disabled={busy}
              onClick={() => void openShopPreview("admin")}
            />
            {/* Saved switches, not the Modules tab draft (plan-modules.md). */}
            {savedFeatures.has("billing.pos") ? (
              <AdminAction
                type="button"
                className="btn btn-secondary"
                icon="till"
                label="POS"
                showLabel
                disabled={busy}
                onClick={() => void openShopPreview("pos")}
              />
            ) : null}
            {savedFeatures.has("orders.kds") ? (
              <AdminAction
                type="button"
                className="btn btn-secondary"
                icon="chef"
                label="KDS"
                showLabel
                disabled={busy}
                onClick={() => void openShopPreview("kds")}
              />
            ) : null}
            <a
              className="btn btn-ghost admin-action admin-action-labeled"
              href={ownerLoginHref}
              target="_blank"
              rel="noopener noreferrer"
            >
              Login page
            </a>
            <AdminActionLink
              href="/superadmin/printer"
              icon="printer"
              label="Printer"
              showLabel
              className="btn btn-ghost"
            />
            {/* Everything this shop did, also when its Audit log is off (audit.md § Superadmin Activity). */}
            <AdminActionLink
              href={shopActivityHref(shop.id)}
              icon="activity"
              label="Activity"
              showLabel
              className="btn btn-ghost"
            />
            <AdminAction
              type="button"
              className="btn btn-ghost"
              icon="resetPassword"
              label="Password"
              showLabel
              disabled={busy}
              onClick={() => void resetPassword()}
            />
            <AdminAction
              type="button"
              className="btn btn-ghost"
              icon="download"
              label="Load demo"
              showLabel
              disabled={busy}
              onClick={() => void loadDemo()}
            />
            <AdminAction
              type="button"
              className="btn btn-ghost"
              icon="trash"
              label="Clear demo"
              showLabel
              disabled={busy}
              onClick={() => void clearDemo()}
            />
          </div>
        </div>
      </section>

      <AdminTabs
        label="Shop sections"
        value={viewTab}
        onChange={setViewTab}
        tabs={[
          { id: "details", label: "Shop details" },
          { id: "modules", label: "Modules" },
          { id: "printers", label: "Printers" },
          { id: "cook-times", label: "Cook times" },
          { id: "manager-pin", label: "Manager PIN" },
          { id: "pos-screen", label: "POS screen" },
          { id: "waiter-rings", label: "Waiter rings" },
        ]}
      />

      {viewTab === "details" ? (
        <>
          <section className="panel">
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
                Edit name, shop code / subdomain, owner username, optional email,
                and status.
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
                <div className="ops-shop-url-field">
                  <a
                    id="edit-shop-url"
                    className="cred-link ops-shop-url-link"
                    href={host.url}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    {host.url}
                  </a>
                  <AdminAction
                    type="button"
                    className="btn btn-ghost"
                    icon="copy"
                    label="Copy shop URL"
                    onClick={() => {
                      void copyText(host.url).then((ok) => {
                        if (ok) flashCopied("Shop URL");
                      });
                    }}
                  />
                </div>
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
                {editStatus === "active" && shop.status !== "active" ? (
                  <p className="muted" style={{ margin: "0.35rem 0 0" }}>
                    {shop.paid_until
                      ? `Save details keeps the next payment on ${formatPlanDate(shop.paid_until)}.`
                      : `Save details ends the trial and sets the next payment to ${formatPlanDate(
                          addOneYearYmd(todayYmd(shop.timezone || "Asia/Kolkata")),
                        )}.`}
                  </p>
                ) : null}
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
            {shop.status === "trial" && shop.trial_ends_at ? (
              <p className="muted" style={{ margin: 0 }}>
                Trial ends {formatDateTime(shop.trial_ends_at)}
              </p>
            ) : null}
          </section>

          <OpsYearlyPlan shop={shop} confirm={confirm} onSaved={applyShop} />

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
                  disabled={busy}
                  onClick={() => void copyShareAll()}
                />
                <AdminAction
                  type="button"
                  className="btn btn-secondary"
                  icon="mail"
                  label="Send WhatsApp"
                  showLabel
                  disabled={busy}
                  onClick={() => void sendWhatsApp()}
                />
                <AdminAction
                  type="button"
                  className="btn btn-ghost"
                  icon="resetPassword"
                  label={
                    sharePassword ? "Reset password again" : "Generate password"
                  }
                  showLabel
                  disabled={busy}
                  onClick={() => void resetPassword()}
                />
              </div>
              <p className="muted">
                Passwords only appear after create or generate/reset. Copy all /
                WhatsApp will offer to generate one if missing.
              </p>
            </div>
            {!sharePassword ? (
              <div className="error" style={{ marginBottom: "0.75rem" }}>
                Password missing. Click <strong>Generate password</strong> so the
                client handoff includes it.
              </div>
            ) : null}
            <dl className="cred-list">
              <CredRow
                label="Link"
                value={loginUrl}
                href={loginUrl}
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
              ) : (
                <div className="cred-row">
                  <dt>Password</dt>
                  <dd>
                    <code className="muted">
                      not on screen — generate to include
                    </code>
                    <AdminAction
                      type="button"
                      className="btn btn-primary"
                      icon="resetPassword"
                      label="Generate password"
                      showLabel
                      disabled={busy}
                      onClick={() => void issueOwnerPassword()}
                    />
                  </dd>
                </div>
              )}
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

          <OpsShopClearData shop={shop} busy={busy} />

          <OpsShopReset shop={shop} busy={busy} onDone={() => void load()} />

          <section className="panel" style={{ marginTop: "1rem" }}>
            <div className="admin-panel-head">
              <h2>Delete shop</h2>
              <AdminAction
                type="button"
                className="btn btn-danger"
                icon="trash"
                label="Delete shop"
                showLabel
                disabled={busy || !!shop.delete_blocked}
                onClick={() => void deleteShop()}
              />
              <p className="muted">
                {shop.delete_blocked
                  ? DELETE_BLOCKED_TEXT[shop.delete_blocked]
                  : "Deletes the shop and all its data for good. Only for shops that never closed a bill."}
              </p>
            </div>
            {deleteError ? (
              <div className="error" role="alert">
                {deleteError}
              </div>
            ) : null}
          </section>
        </>
      ) : viewTab === "printers" ? (
        <>
          <OpsShopPrinters shop={shop} busy={busy} onTurnOnPrinters={() => void turnOnPrinters()} />
          <OpsExpenseVouchers shopId={shop.id} />
        </>
      ) : viewTab === "cook-times" ? (
        <OpsCookTimes shopId={shop.id} />
      ) : viewTab === "manager-pin" ? (
        <OpsManagerPin shopId={shop.id} />
      ) : viewTab === "pos-screen" ? (
        <OpsPosScreen shopId={shop.id} />
      ) : viewTab === "waiter-rings" ? (
        <OpsWaiterRings shopId={shop.id} />
      ) : (
        <section className="panel">
          <div className="admin-panel-head">
            <h2>{onPaidPlan ? "Modules" : "Modules & trial"}</h2>
            <AdminAction
              type="button"
              className="btn btn-primary"
              icon="save"
              label={busy ? "Saving…" : "Save modules"}
              showLabel
              disabled={busy || !!moduleSave || (onPaidPlan && !modulesDirty)}
              onClick={() => saveModulesAndTrial()}
            />
            <p className="muted" aria-live="polite">
              Each switch shows what changes before it moves. Save shows one summary,
              then applies the switches{onPaidPlan ? "" : " and the trial length"}.
              {modulesDirty ? <strong> Module changes not saved yet.</strong> : null}
            </p>
          </div>
          {moduleError ? (
            <div className="error" role="alert">
              <p style={{ margin: 0 }}>{moduleError.message}</p>
              {moduleError.blockers.length ? (
                <ul style={{ margin: ".35rem 0 0", paddingLeft: "1.1rem" }}>
                  {moduleError.blockers.map((b) => (
                    <li key={`${b.key}:${b.code}`}>{b.message}</li>
                  ))}
                </ul>
              ) : null}
              {moduleError.requestId ? (
                <p style={{ margin: ".35rem 0 0" }}>Ref: {moduleError.requestId}</p>
              ) : null}
            </div>
          ) : null}
          {onPaidPlan ? null : (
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
          )}
          <PlanModulesPanel
            catalogState={catalogState}
            enabled={modules}
            onChange={setModules}
            loadPreview={loadPreview}
            disabled={busy}
            idPrefix="shop-mod"
          />
          {seedNote ? (
            <p className="muted" style={{ marginTop: "1rem" }}>
              Demo loaded: {seedNote.categories ?? "—"} categories,{" "}
              {seedNote.menu_items} menu items
              {seedNote.menu_variants != null
                ? ` (${seedNote.menu_variants} portion prices)`
                : ""}
              , {seedNote.stock_items ?? seedNote.stock_added} stock,{" "}
              {seedNote.tables_added} tables.
            </p>
          ) : null}
          {clearedNote ? (
            <p className="muted" style={{ marginTop: "1rem" }}>
              Demo cleared: {clearedNote.categories} categories,{" "}
              {clearedNote.menu_items} menu items, {clearedNote.staff} demo
              staff.
            </p>
          ) : null}
        </section>
      )}
    </>
  );
}
