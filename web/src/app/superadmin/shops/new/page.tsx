"use client";

import { FormEvent, Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";

import { AdminAction } from "@/components/admin/AdminAction";
import { PlanModulesPanel } from "@/components/admin/PlanModulesPanel";
import { PrinterTickBox } from "@/components/admin/PrinterTickBox";
import { api, ApiError } from "@/lib/admin/api";
import { DEFAULT_TRIAL_DAYS, describePreset } from "@/lib/admin/planModules";
import { useModuleCatalog } from "@/lib/admin/useModuleCatalog";
import {
  opsApi,
  shopHost,
  stashCreatedLogin,
  type OpsCreated,
} from "@/lib/admin/opsShops";

function NewShopForm() {
  const router = useRouter();
  const search = useSearchParams();
  const [name, setName] = useState("");
  const [slug, setSlug] = useState("");
  const [ownerUsername, setOwnerUsername] = useState("");
  const [ownerEmail, setOwnerEmail] = useState("");
  const [usernameTouched, setUsernameTouched] = useState(false);
  const [password, setPassword] = useState("");
  const [trialDays, setTrialDays] = useState(String(DEFAULT_TRIAL_DAYS));
  const catalogState = useModuleCatalog();
  const moduleCatalog = catalogState.catalog;
  // null = not picked yet: the catalog's default preset (Basic) once it loads.
  const [picked, setPicked] = useState<Set<string> | null>(null);
  const modules =
    picked ?? new Set(moduleCatalog?.presets[moduleCatalog.default_preset] ?? []);
  const [seedDemo, setSeedDemo] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const n = search.get("name");
    const s = search.get("slug");
    const e = search.get("email");
    if (n) setName(n);
    if (s) {
      setSlug(s);
      if (!usernameTouched) setOwnerUsername(s.toLowerCase());
    }
    if (e) setOwnerEmail(e);
  }, [search, usernameTouched]);

  async function onCreate(e: FormEvent) {
    e.preventDefault();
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
      const code = slug.trim().toLowerCase();
      const body: Record<string, unknown> = {
        name: name.trim(),
        slug: code,
        owner_username: (ownerUsername.trim() || code).toLowerCase(),
        trial_days: days,
        seed_demo: seedDemo,
      };
      // No catalog (it failed to load): leave both out and the server uses its default preset.
      if (moduleCatalog) {
        body.preset = describePreset(moduleCatalog, modules).preset;
        body.features = [...modules];
      }
      const email = ownerEmail.trim().toLowerCase();
      if (email) body.owner_email = email;
      if (password.trim()) body.password = password.trim();
      const data = await api<OpsCreated>("/ops/tenants/", {
        method: "POST",
        ...opsApi,
        body,
      });
      stashCreatedLogin(data.login);
      router.replace(`/superadmin/shops/${data.tenant.id}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Create failed");
    } finally {
      setBusy(false);
    }
  }

  const previewHost = shopHost(slug.trim().toLowerCase() || "harbor");

  return (
    <section className="panel">
      <div className="admin-panel-head">
        <h2>Provision trial shop</h2>
        <p className="muted">
          Default {DEFAULT_TRIAL_DAYS}-day trial (customizable). The shop starts with an
          empty menu and floor unless you load the Kerala demo.
        </p>
      </div>
      {error ? <div className="error">{error}</div> : null}
      <form id="ops-new-shop" onSubmit={onCreate}>
        <div className="form-row">
          <div className="field">
            <label htmlFor="shop-name">Shop name</label>
            <input
              id="shop-name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Harbor Cafe"
              required
            />
          </div>
          <div className="field">
            <label htmlFor="shop-slug">Shop code / subdomain</label>
            <input
              id="shop-slug"
              value={slug}
              onChange={(e) => {
                const next = e.target.value;
                setSlug(next);
                if (!usernameTouched) {
                  setOwnerUsername(next.trim().toLowerCase());
                }
              }}
              placeholder="harbor"
              autoComplete="off"
            />
          </div>
        </div>
        <div className="form-row">
          <div className="field">
            <label htmlFor="shop-domain">Domain</label>
            <input id="shop-domain" value={previewHost.domain} readOnly />
          </div>
          <div className="field">
            <label htmlFor="shop-url">Shop URL</label>
            <input id="shop-url" value={previewHost.url} readOnly />
          </div>
        </div>
        <div className="form-row">
          <div className="field">
            <label htmlFor="owner-username">Owner username</label>
            <input
              id="owner-username"
              type="text"
              value={ownerUsername}
              onChange={(e) => {
                setUsernameTouched(true);
                setOwnerUsername(e.target.value);
              }}
              placeholder={slug.trim().toLowerCase() || "harbor"}
              autoComplete="off"
              required
            />
          </div>
          <div className="field">
            <label htmlFor="owner-email">Owner email (optional)</label>
            <input
              id="owner-email"
              type="email"
              value={ownerEmail}
              onChange={(e) => setOwnerEmail(e.target.value)}
              placeholder="Not required — leave blank"
            />
          </div>
        </div>
        <div className="form-row">
          <div className="field">
            <label htmlFor="owner-pass">Owner password (optional)</label>
            <input
              id="owner-pass"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Leave blank to generate"
              autoComplete="new-password"
            />
          </div>
          <div className="field">
            <label htmlFor="trial-days">Trial days</label>
            <input
              id="trial-days"
              type="number"
              min={1}
              max={365}
              value={trialDays}
              onChange={(e) => setTrialDays(e.target.value)}
              placeholder={String(DEFAULT_TRIAL_DAYS)}
              required
            />
          </div>
        </div>
        <div className="field" role="group" aria-labelledby="create-mod-label">
          <span id="create-mod-label" style={{ fontSize: "0.85rem", fontWeight: 600 }}>
            Plan modules
          </span>
          <PlanModulesPanel
            catalogState={catalogState}
            enabled={modules}
            onChange={setPicked}
            disabled={busy}
            idPrefix="create-mod"
          />
        </div>
        <PrinterTickBox
          id="create-seed-demo"
          title="Load Kerala demo"
          hint="Sample menu with photos, tables T1–T8, stock and demo staff (cashier / kitchen / waiter, password pass12345). For demos only — leave off for a real shop. You can load or clear it later from the shop page."
          checked={seedDemo}
          onChange={setSeedDemo}
        />
        <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
          <AdminAction
            className="btn btn-primary"
            type="submit"
            disabled={busy}
            icon="plus"
            label={busy ? "Creating…" : "Create trial shop"}
            showLabel
          />
          <AdminAction
            className="btn btn-ghost"
            type="button"
            disabled={busy}
            icon="back"
            label="Cancel"
            showLabel
            onClick={() => router.push("/superadmin/shops")}
          />
        </div>
      </form>
    </section>
  );
}

export default function OpsNewShopPage() {
  return (
    <>
      <Suspense fallback={<p className="muted">Loading…</p>}>
        <NewShopForm />
      </Suspense>
    </>
  );
}
