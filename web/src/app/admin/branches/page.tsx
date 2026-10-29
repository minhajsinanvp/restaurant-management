"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminDrawer } from "@/components/admin/AdminDrawer";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { AdminIcon } from "@/components/admin/AdminIcon";
import { AdminListSkeleton } from "@/components/admin/AdminListSkeleton";
import { api, ApiError } from "@/lib/admin/api";
import { useRememberedRefresh } from "@/lib/admin/rememberedGets";
import { getSession, setBranchId } from "@/lib/admin/session";
import { useAdminSession } from "@/lib/admin/useAdminSession";
import {
  fieldErrorsFrom,
  fssaiError,
  gstinError,
  type ShopSettings,
} from "@/lib/shopProfile";

import "@/styles/shop-profile.css";

type LegalForm = { gstin: string; fssai_license: string; state_code: string; phone: string; address: string };

type Branch = {
  id: string;
  code: string;
  name: string;
  address: string;
  gstin: string;
  fssai_license: string;
  state_code: string;
  phone: string;
  is_default: boolean;
  is_active: boolean;
};

export default function BranchesPage() {
  const router = useRouter();
  const session = useAdminSession();
  const [rows, setRows] = useState<Branch[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [formOpen, setFormOpen] = useState(false);
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [address, setAddress] = useState("");
  const [legalFor, setLegalFor] = useState<Branch | null>(null);
  const [legal, setLegal] = useState<LegalForm>({ gstin: "", fssai_license: "", state_code: "", phone: "", address: "" });
  const [legalErrors, setLegalErrors] = useState<Record<string, string>>({});
  const [shop, setShop] = useState<ShopSettings | null>(null);

  const load = useCallback(async () => {
    try {
      const list = await api<Branch[]>("/branches/?all=1", { remember: true });
      setRows(list);
      const active = list.filter((b) => b.is_active);
      const current = getSession().branchId;
      const currentStillOk = active.find((b) => b.id === current);
      const pick =
        currentStillOk?.id ||
        active.find((b) => b.is_default)?.id ||
        active[0]?.id ||
        null;
      if (pick) {
        setBranchId(pick);
        setActiveId(pick);
      } else {
        setBranchId(null);
        setActiveId(null);
      }
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/admin/login");
        return;
      }
      setError(err instanceof ApiError ? err.message : "Load failed");
    }
    setLoaded(true);
  }, [router]);

  useRememberedRefresh(load);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/admin/login");
      return;
    }
    void load();
  }, [load, router, session.ready, session.token]);

  async function onCreate(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      await api("/branches/", {
        method: "POST",
        body: {
          code: code.trim(),
          name: name.trim() || code.trim(),
          address: address.trim(),
        },
      });
      setCode("");
      setName("");
      setAddress("");
      setFormOpen(false);
      setNote("Branch created");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Create failed");
    } finally {
      setBusy(false);
    }
  }

  function openAdd() {
    setCode("");
    setName("");
    setAddress("");
    setFormOpen(true);
  }

  function closeForm() {
    setCode("");
    setName("");
    setAddress("");
    setFormOpen(false);
  }

  async function makeDefault(id: string) {
    setBusy(true);
    setError(null);
    try {
      await api(`/branches/${id}/default/`, { method: "POST", body: {} });
      setBranchId(id);
      setActiveId(id);
      setNote("Default set · now working this branch (reload Tables to see floor)");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Update failed");
    } finally {
      setBusy(false);
    }
  }

  async function setActive(id: string, is_active: boolean) {
    setBusy(true);
    setError(null);
    try {
      await api(`/branches/${id}/`, {
        method: "PATCH",
        body: { is_active },
      });
      if (!is_active && getSession().branchId === id) {
        setBranchId(null);
        setActiveId(null);
      }
      setNote(
        is_active
          ? "Branch activated"
          : "Branch deactivated — hidden from POS; tap Use on another shop",
      );
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Update failed");
    } finally {
      setBusy(false);
    }
  }

  async function openLegal(b: Branch) {
    setLegalFor(b);
    setLegal({
      gstin: b.gstin || "",
      fssai_license: b.fssai_license || "",
      state_code: b.state_code || "",
      phone: b.phone || "",
      address: b.address || "",
    });
    setLegalErrors({});
    if (!shop) {
      try {
        setShop(await api<ShopSettings>("/tenant/settings/"));
      } catch {
        /* state list falls back to free text below */
      }
    }
  }

  async function saveLegal(e: FormEvent) {
    e.preventDefault();
    if (!legalFor) return;
    const local: Record<string, string> = {};
    const g = gstinError(legal.gstin, legal.state_code || undefined);
    if (g) local.gstin = g;
    const f = fssaiError(legal.fssai_license);
    if (f) local.fssai_license = f;
    setLegalErrors(local);
    if (Object.keys(local).length) return;
    setBusy(true);
    setError(null);
    try {
      await api(`/branches/${legalFor.id}/`, { method: "PATCH", body: { ...legal } });
      setLegalFor(null);
      setNote(`Bill details saved for ${legalFor.name}`);
      await load();
    } catch (err) {
      if (err instanceof ApiError) {
        const fields = fieldErrorsFrom(err.details);
        setLegalErrors(fields);
        if (!Object.keys(fields).length) setError(err.message);
      } else {
        setError("Save failed");
      }
    } finally {
      setBusy(false);
    }
  }

  function selectWorking(id: string) {
    setBranchId(id);
    setActiveId(id);
    setNote("Working this shop now — open Tables / Inventory (refresh if already open)");
  }

  return (
    <>

      <p className="muted">
        Same login for every shop. Tap <strong>Use</strong> to work that outlet
        (tables / stock). Inactive rows stay listed so you can Activate again —
        they do not appear on POS.
      </p>
      {error ? <div className="error">{error}</div> : null}
      {note ? <p className="muted">{note}</p> : null}

      <section className="panel">
          <div className="admin-panel-head">
            <h2>Locations ({rows.length})</h2>
            {rows.length > 0 ? (
              <AdminAction
                type="button"
                className="btn btn-primary"
                icon="plus"
                label="Add branch"
                showLabel
                disabled={busy}
                onClick={openAdd}
              />
            ) : null}
          </div>
          {!loaded ? (
            <AdminListSkeleton />
          ) : rows.length === 0 ? (
            <AdminEmptyState
              icon="link"
              title="No branches yet"
              description="Add your first location for tables, stock, and POS."
              actionLabel="Add branch"
              onAction={openAdd}
            />
          ) : (
            <div className="admin-card-grid" role="list" aria-label="Branches">
              {rows.map((b) => {
                const status = !b.is_active ? "off" : activeId === b.id ? "working" : b.is_default ? "default" : "active";
                return (
                  <article
                    key={b.id}
                    className={`admin-entity-card${activeId === b.id ? " is-selected" : ""}`}
                    data-status={status}
                    role="listitem"
                  >
                    <div className="admin-entity-card-top">
                      <span className="admin-entity-card-icon" aria-hidden="true">
                        <AdminIcon name="link" />
                      </span>
                      <span className="admin-status" data-status={!b.is_active ? "off" : activeId === b.id ? "occupied" : "active"}>
                        {!b.is_active ? "inactive" : activeId === b.id ? "working" : b.is_default ? "default" : "active"}
                      </span>
                    </div>
                    <div className="admin-entity-card-body">
                      <strong className="admin-entity-card-title">{b.name}</strong>
                      <span className="admin-entity-card-subtitle">{b.code}</span>
                      {b.address ? <span className="admin-entity-card-meta">{b.address}</span> : null}
                      {b.gstin || b.fssai_license ? (
                        <span className="admin-entity-card-meta">
                          {b.gstin ? `GSTIN ${b.gstin}` : ""}
                          {b.gstin && b.fssai_license ? " · " : ""}
                          {b.fssai_license ? `FSSAI ${b.fssai_license}` : ""}
                        </span>
                      ) : null}
                    </div>
                    <div className="admin-entity-card-actions">
                      {b.is_active ? (
                        <AdminAction
                          type="button"
                          className="btn btn-primary"
                          disabled={busy}
                          onClick={() => selectWorking(b.id)}
                          icon="check"
                          label={`Use · ${b.name}`}
                        />
                      ) : null}
                      <AdminAction
                        type="button"
                        className="btn btn-ghost"
                        disabled={busy}
                        onClick={() => void openLegal(b)}
                        icon="edit"
                        label={`Bill details (GSTIN/FSSAI) · ${b.name}`}
                      />
                      {!b.is_default && b.is_active ? (
                        <AdminAction
                          type="button"
                          className="btn btn-secondary"
                          disabled={busy}
                          onClick={() => void makeDefault(b.id)}
                          icon="star"
                          label={`Set default · ${b.name}`}
                        />
                      ) : null}
                      {b.is_active && !b.is_default ? (
                        <AdminAction
                          type="button"
                          className="btn btn-ghost"
                          disabled={busy}
                          onClick={() => void setActive(b.id, false)}
                          icon="power"
                          label={`Deactivate · ${b.name}`}
                        />
                      ) : null}
                      {!b.is_active ? (
                        <AdminAction
                          type="button"
                          className="btn btn-ghost"
                          disabled={busy}
                          onClick={() => void setActive(b.id, true)}
                          icon="power"
                          label={`Activate · ${b.name}`}
                        />
                      ) : null}
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </section>

      <AdminDrawer open={formOpen} title="Add branch" onClose={closeForm}>
          <form onSubmit={onCreate}>
            <div className="field">
              <label htmlFor="bcode">Code</label>
              <input
                id="bcode"
                value={code}
                onChange={(e) => setCode(e.target.value)}
                placeholder="koramangala"
                required
                disabled={busy}
              />
            </div>
            <div className="field">
              <label htmlFor="bname">Name</label>
              <input
                id="bname"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Koramangala"
                disabled={busy}
              />
            </div>
            <div className="field">
              <label htmlFor="baddr">Address</label>
              <input
                id="baddr"
                value={address}
                onChange={(e) => setAddress(e.target.value)}
                disabled={busy}
              />
            </div>
            <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
              <AdminAction
                type="submit"
                className="btn btn-primary"
                disabled={busy}
                icon="plus"
                label="Add branch"
                showLabel
              />
              <AdminAction
                type="button"
                className="btn btn-ghost"
                disabled={busy}
                onClick={closeForm}
                icon="close"
                label="Cancel"
                showLabel
              />
            </div>
          </form>
      </AdminDrawer>

      <AdminDrawer
        open={!!legalFor}
        title={legalFor ? `Bill details · ${legalFor.name}` : "Bill details"}
        onClose={() => setLegalFor(null)}
      >
        <form onSubmit={saveLegal} noValidate>
          <p className="sp-hint" style={{ marginBottom: "0.75rem" }}>
            Leave a field blank to use the shop profile value. A branch in another state needs
            its own GSTIN.
          </p>
          {(
            [
              ["gstin", "GSTIN", "Blank = shop GSTIN"],
              ["fssai_license", "FSSAI licence number", "14 digits · blank = shop licence"],
              ["phone", "Phone on bill", ""],
              ["address", "Address on bill", "Blank = shop address"],
            ] as [keyof LegalForm, string, string][]
          ).map(([k, label, hint]) => (
            <div key={k} className={`field${legalErrors[k] ? " has-error" : ""}`}>
              <label htmlFor={`bl-${k}`}>{label}</label>
              <input
                id={`bl-${k}`}
                value={legal[k]}
                onChange={(e) =>
                  setLegal((l) => ({ ...l, [k]: k === "gstin" ? e.target.value.toUpperCase() : e.target.value }))
                }
                disabled={busy}
                aria-invalid={!!legalErrors[k]}
                maxLength={k === "gstin" ? 15 : k === "fssai_license" ? 14 : undefined}
              />
              {legalErrors[k] ? (
                <p className="sp-error" role="alert">{legalErrors[k]}</p>
              ) : hint ? (
                <p className="sp-hint">{hint}</p>
              ) : null}
            </div>
          ))}
          <div className={`field${legalErrors.state_code ? " has-error" : ""}`}>
            <label htmlFor="bl-state">State</label>
            <select
              id="bl-state"
              value={legal.state_code}
              onChange={(e) => setLegal((l) => ({ ...l, state_code: e.target.value }))}
              disabled={busy}
            >
              <option value="">Same as shop</option>
              {(shop?.options.states ?? []).map((st) => (
                <option key={st.code} value={st.code}>
                  {st.code} · {st.name}
                </option>
              ))}
            </select>
            {legalErrors.state_code ? <p className="sp-error" role="alert">{legalErrors.state_code}</p> : null}
          </div>
          <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
            <AdminAction type="submit" className="btn btn-primary" disabled={busy} icon="save" label="Save bill details" showLabel />
            <AdminAction type="button" className="btn btn-ghost" disabled={busy} onClick={() => setLegalFor(null)} icon="close" label="Cancel" showLabel />
          </div>
        </form>
      </AdminDrawer>

    </>
  );
}
