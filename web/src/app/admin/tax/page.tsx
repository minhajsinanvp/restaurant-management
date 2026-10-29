"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminDrawer } from "@/components/admin/AdminDrawer";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { AdminListSkeleton } from "@/components/admin/AdminListSkeleton";
import { api, ApiError } from "@/lib/admin/api";
import { useRememberedRefresh } from "@/lib/admin/rememberedGets";
import { useAdminSession } from "@/lib/admin/useAdminSession";

type TaxProfile = {
  id: string;
  code: string;
  name: string;
  rate_percent: string;
  split_halves: boolean;
  is_default: boolean;
  is_active: boolean;
};

export default function TaxPage() {
  const router = useRouter();
  const session = useAdminSession();
  const [rows, setRows] = useState<TaxProfile[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [formOpen, setFormOpen] = useState(false);
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [rate, setRate] = useState("5");

  const load = useCallback(async () => {
    try {
      const data = await api<TaxProfile[]>("/tax-profiles/?all=1", { remember: true });
      setRows(data);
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
      await api("/tax-profiles/", {
        method: "POST",
        body: {
          code: code.trim(),
          name: name.trim(),
          rate_percent: rate.trim(),
          split_halves: true,
        },
      });
      setCode("");
      setName("");
      setRate("5");
      setFormOpen(false);
      setNote("Tax profile created");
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
    setRate("5");
    setFormOpen(true);
  }

  function closeForm() {
    setCode("");
    setName("");
    setRate("5");
    setFormOpen(false);
  }

  async function setDefault(p: TaxProfile) {
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      await api(`/tax-profiles/${p.id}/default/`, { method: "POST", body: {} });
      setNote(`${p.name} is now the shop default`);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Set default failed");
    } finally {
      setBusy(false);
    }
  }

  async function toggleActive(p: TaxProfile) {
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      await api(`/tax-profiles/${p.id}/`, {
        method: "PATCH",
        body: { is_active: !p.is_active },
      });
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Update failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>

      <p className="muted">
        India GST: pick one slab as <strong>shop default</strong> (e.g. 5%). Billing uses
        that combined rate. Receipt shows <strong>CGST + SGST</strong> as equal halves
        (2.5% + 2.5% of taxable for a 5% slab). Menu items can override per item; leave
        “Shop default” for normal cafe use.
      </p>
      {error ? <div className="error">{error}</div> : null}
      {note ? <p className="muted">{note}</p> : null}

      <section className="panel">
          <div className="admin-panel-head">
            <h2>Slabs</h2>
            {rows.length > 0 ? (
              <AdminAction
                type="button"
                className="btn btn-primary"
                icon="plus"
                label="Add tax slab"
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
              icon="reports"
              title="No tax slabs yet"
              description="Add a GST slab and set one as the shop default."
              actionLabel="Add tax slab"
              onAction={openAdd}
            />
          ) : (
          <ul className="lines">
            {rows.map((p) => (
              <li key={p.id}>
                <span>
                  <strong>{p.name}</strong>
                  <span className="muted">
                    {" "}
                    · {p.code} · {p.rate_percent}% GST
                    {p.split_halves
                      ? ` (CGST ${Number(p.rate_percent) / 2}% + SGST ${Number(p.rate_percent) / 2}%)`
                      : ""}
                    {p.is_default ? " · default" : ""}
                    {!p.is_active ? " · inactive" : ""}
                  </span>
                </span>
                <span style={{ display: "flex", gap: "0.4rem" }}>
                  {!p.is_default && p.is_active ? (
                    <AdminAction
                      type="button"
                      className="btn btn-secondary"
                      disabled={busy}
                      onClick={() => void setDefault(p)}
                      icon="star"
                      label={`Set default · ${p.name}`}
                    />
                  ) : null}
                  <AdminAction
                    type="button"
                    className="btn btn-ghost"
                    disabled={busy || p.is_default}
                    onClick={() => void toggleActive(p)}
                    icon="power"
                    label={`${p.is_active ? "Deactivate" : "Activate"} · ${p.name}`}
                  />
                </span>
              </li>
            ))}
          </ul>
          )}
        </section>

      <AdminDrawer open={formOpen} title="Add tax slab" onClose={closeForm}>
          <form onSubmit={onCreate} className="stack-form">
            <div className="field">
              <label htmlFor="tax-code">Code</label>
              <input
                id="tax-code"
                value={code}
                onChange={(e) => setCode(e.target.value)}
                placeholder="gst_28"
                required
                disabled={busy}
              />
            </div>
            <div className="field">
              <label htmlFor="tax-name">Name</label>
              <input
                id="tax-name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="GST 28%"
                required
                disabled={busy}
              />
            </div>
            <div className="field">
              <label htmlFor="tax-rate">Rate %</label>
              <input
                id="tax-rate"
                inputMode="decimal"
                value={rate}
                onChange={(e) => setRate(e.target.value)}
                required
                disabled={busy}
              />
            </div>
            <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
              <AdminAction
                type="submit"
                className="btn btn-primary"
                disabled={busy}
                icon="plus"
                label="Add tax slab"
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

    </>
  );
}
