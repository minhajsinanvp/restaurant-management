"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { AdminAction, AdminActionLink } from "@/components/admin/AdminAction";
import { AdminDrawer } from "@/components/admin/AdminDrawer";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { AdminIcon } from "@/components/admin/AdminIcon";
import { AdminListSkeleton } from "@/components/admin/AdminListSkeleton";
import { OpsPrinterTrouble, OpsSetupChip } from "@/components/admin/OpsPrinterTrouble";
import { api, ApiError } from "@/lib/admin/api";
import { useRememberedRefresh } from "@/lib/admin/rememberedGets";
import { formatDateTime } from "@/lib/datetime";
import { opsApi, opsPrinterLine, type OpsShop } from "@/lib/admin/opsShops";
import { useConfirmDialog } from "@/lib/ui/useConfirmDialog";

type TokenAction = "create" | "rotate" | "confirm" | "republish";

export default function SuperadminPrinterPage() {
  const router = useRouter();
  const { confirm, dialog } = useConfirmDialog();
  const [shops, setShops] = useState<OpsShop[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [revealed, setRevealed] = useState<Record<string, string>>({});
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [republishShop, setRepublishShop] = useState<OpsShop | null>(null);

  const load = useCallback(async () => {
    try {
      const rows = await api<OpsShop[]>("/ops/tenants/", { ...opsApi, remember: true });
      setShops(rows);
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load shops");
    }
    setLoaded(true);
  }, []);

  useRememberedRefresh(load);

  useEffect(() => {
    void load();
  }, [load]);

  async function runAction(shop: OpsShop, action: TokenAction) {
    setBusyId(shop.id);
    try {
      const data = await api<{
        print_agent_token: string;
        print_agent_confirmed: boolean;
        tenant: OpsShop;
      }>(`/ops/tenants/${shop.id}/print-agent-token/`, {
        method: "POST",
        ...opsApi,
        body: { action },
      });
      const token = data.print_agent_token;
      setRevealed((prev) => ({ ...prev, [shop.id]: token }));
      setShops((rows) =>
        rows.map((s) =>
          s.id === shop.id
            ? {
                ...s,
                ...data.tenant,
                print_agent_token: token,
                print_agent_confirmed: data.print_agent_confirmed,
              }
            : s,
        ),
      );
      setError(null);
      setRepublishShop(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Token action failed");
    } finally {
      setBusyId(null);
    }
  }

  async function confirmToken(shop: OpsShop) {
    const ok = await confirm({
      title: `Confirm print token for ${shop.slug}?`,
      body: "Only confirm after you put this token in config.yaml and built the cafe print app. After this the token is read-only until Republish.",
      confirmLabel: "Confirm token",
    });
    if (ok) await runAction(shop, "confirm");
  }

  async function copyToken(shop: OpsShop) {
    const token = revealed[shop.id] || shop.print_agent_token;
    if (!token) {
      await runAction(shop, "create");
      return;
    }
    try {
      await navigator.clipboard.writeText(token);
      setCopiedId(shop.id);
      window.setTimeout(() => setCopiedId(null), 2000);
      setError(null);
    } catch {
      setError("Could not copy token");
    }
  }

  return (
    <>
      {dialog}
      <section className="panel">
        <div className="admin-panel-head">
          <h2>Print apps</h2>
          <p className="muted">
            Each shop’s print apps at a glance; open one for the full list. Token: create → put in
            Mac <code>config.yaml</code> → build app →{" "}
            <strong>Confirm</strong>. After confirm, token is read-only until{" "}
            <strong>Republish</strong>.
          </p>
        </div>
        {error ? <div className="error">{error}</div> : null}

        {!loaded ? (
          <AdminListSkeleton />
        ) : shops.length === 0 ? (
          <AdminEmptyState
            icon="printer"
            title="No shops yet"
            description="Create a shop first, then manage its print-agent token here."
            actionLabel="New shop"
            onAction={() => router.push("/superadmin/shops/new")}
          />
        ) : (
          <div className="admin-card-grid" role="list" aria-label="Printer tokens">
            {shops.map((shop) => {
              const token = revealed[shop.id] || shop.print_agent_token || "";
              const confirmed = Boolean(shop.print_agent_confirmed);
              const busy = busyId === shop.id;
              const printers = opsPrinterLine(
                shop.print_agents_summary,
                (shop.features || []).includes("hardware.print"),
              );
              return (
                <article key={shop.id} className="admin-entity-card" role="listitem">
                  <div className="admin-entity-card-top">
                    <span className="admin-entity-card-icon" aria-hidden="true">
                      {shop.name.slice(0, 1).toUpperCase()}
                    </span>
                    <span
                      className="admin-status"
                      data-status={confirmed ? "active" : "off"}
                    >
                      {confirmed ? "confirmed" : "draft"}
                    </span>
                  </div>
                  <div className="admin-entity-card-body">
                    <strong className="admin-entity-card-title">{shop.name}</strong>
                    <span className="admin-entity-card-subtitle">{shop.slug}</span>
                    <span
                      className={
                        printers.tone === "warn"
                          ? "admin-entity-card-meta admin-agent-printer-warn"
                          : "admin-entity-card-meta"
                      }
                    >
                      {printers.tone === "warn" ? <AdminIcon name="warning" /> : null}{" "}
                      {printers.text}
                    </span>
                    <OpsPrinterTrouble summary={shop.print_agents_summary} />
                    <OpsSetupChip summary={shop.print_agents_summary} />
                    {token ? (
                      <span
                        className="admin-entity-card-meta"
                        style={{ wordBreak: "break-all" }}
                      >
                        {token}
                      </span>
                    ) : (
                      <span className="admin-entity-card-meta">Not created</span>
                    )}
                    {confirmed && shop.print_agent_confirmed_at ? (
                      <span className="admin-entity-card-meta">
                        {format12h(shop.print_agent_confirmed_at)}
                      </span>
                    ) : null}
                  </div>
                  <div className="admin-entity-card-actions">
                    <AdminActionLink
                      href={`/superadmin/shops/${shop.id}?tab=printers`}
                      className="btn btn-ghost"
                      icon="printer"
                      label={`Printers of ${shop.name}`}
                    />
                    {!confirmed ? (
                      <>
                        <AdminAction
                          type="button"
                          className="btn btn-primary"
                          icon="plus"
                          label={token ? "Show token" : "Create token"}
                          disabled={busy}
                          onClick={() => void runAction(shop, "create")}
                        />
                        <AdminAction
                          type="button"
                          className="btn btn-ghost"
                          icon="copy"
                          label={copiedId === shop.id ? "Copied" : "Copy"}
                          disabled={busy || !token}
                          onClick={() => void copyToken(shop)}
                        />
                        <AdminAction
                          type="button"
                          className="btn btn-ghost"
                          icon="refresh"
                          label="Rotate"
                          disabled={busy || !token}
                          onClick={() => void runAction(shop, "rotate")}
                        />
                        <AdminAction
                          type="button"
                          className="btn btn-secondary"
                          icon="check"
                          label="Confirm"
                          disabled={busy || !token}
                          onClick={() => void confirmToken(shop)}
                        />
                      </>
                    ) : (
                      <>
                        <AdminAction
                          type="button"
                          className="btn btn-ghost"
                          icon="copy"
                          label={
                            copiedId === shop.id ? "Copied" : "Copy (read-only)"
                          }
                          disabled={busy || !token}
                          onClick={() => void copyToken(shop)}
                        />
                        <AdminAction
                          type="button"
                          className="btn btn-secondary"
                          icon="unlock"
                          label="Republish…"
                          disabled={busy}
                          onClick={() => setRepublishShop(shop)}
                        />
                      </>
                    )}
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </section>

      <AdminDrawer
        open={Boolean(republishShop)}
        title="Republish print token?"
        onClose={() => setRepublishShop(null)}
      >
        {republishShop ? (
          <>
            <p>
              <strong>{republishShop.name}</strong> (
              <code>{republishShop.slug}</code>) already has a built MeelMate
              Print.app using the current token.
            </p>
            <p className="muted">
              After republish you can rotate — then rebuild and reinstall the cafe
              Mac app.
            </p>
            <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
              <AdminAction
                type="button"
                className="btn btn-ghost"
                icon="close"
                label="Cancel — keep current"
                showLabel
                onClick={() => setRepublishShop(null)}
              />
              <AdminAction
                type="button"
                className="btn btn-primary"
                icon="unlock"
                label={
                  busyId === republishShop.id ? "…" : "Unlock for republish"
                }
                showLabel
                disabled={busyId === republishShop.id}
                onClick={() => void runAction(republishShop, "republish")}
              />
            </div>
          </>
        ) : null}
      </AdminDrawer>
    </>
  );
}

function format12h(iso: string): string {
  return formatDateTime(iso, iso, {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    second: "2-digit",
  });
}
