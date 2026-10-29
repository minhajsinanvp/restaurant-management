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
import { useAdminSession } from "@/lib/admin/useAdminSession";
import { useConfirmDialog } from "@/lib/ui/useConfirmDialog";

type Supplier = {
  id: string;
  name: string;
  code: string;
  phone: string;
  email: string;
  gstin: string;
  address: string;
  contact_person: string;
  notes: string;
  is_active: boolean;
};

const emptyForm = {
  name: "",
  code: "",
  phone: "",
  email: "",
  gstin: "",
  address: "",
  contact_person: "",
  notes: "",
};

export default function SuppliersPage() {
  const router = useRouter();
  const session = useAdminSession();
  const { confirm, dialog } = useConfirmDialog();
  const [rows, setRows] = useState<Supplier[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [showInactive, setShowInactive] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [formOpen, setFormOpen] = useState(false);
  const [form, setForm] = useState(emptyForm);
  const [editId, setEditId] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const qs = showInactive ? "?active=all" : "?active=1";
      const data = await api<Supplier[]>(`/inventory/suppliers/${qs}`, { remember: true });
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
  }, [router, showInactive]);

  useRememberedRefresh(load);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/admin/login");
      return;
    }
    void load();
  }, [load, router, session.ready, session.token]);

  function startEdit(s: Supplier) {
    setEditId(s.id);
    setForm({
      name: s.name,
      code: s.code,
      phone: s.phone || "",
      email: s.email || "",
      gstin: s.gstin || "",
      address: s.address || "",
      contact_person: s.contact_person || "",
      notes: s.notes || "",
    });
    setNote(null);
    setFormOpen(true);
  }

  function resetForm() {
    setEditId(null);
    setForm(emptyForm);
    setFormOpen(false);
  }

  function openAdd() {
    setEditId(null);
    setForm(emptyForm);
    setNote(null);
    setFormOpen(true);
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (!form.name.trim()) {
      setError("Name required");
      return;
    }
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      const body = {
        name: form.name.trim(),
        code: form.code.trim(),
        phone: form.phone.trim(),
        email: form.email.trim(),
        gstin: form.gstin.trim(),
        address: form.address.trim(),
        contact_person: form.contact_person.trim(),
        notes: form.notes.trim(),
      };
      if (editId) {
        await api<Supplier>(`/inventory/suppliers/${editId}/`, {
          method: "PATCH",
          body,
        });
        setNote("Supplier updated");
      } else {
        await api<Supplier>("/inventory/suppliers/", {
          method: "POST",
          body,
        });
        setNote("Supplier created");
      }
      resetForm();
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Save failed");
    } finally {
      setBusy(false);
    }
  }

  async function deactivate(id: string) {
    const ok = await confirm({
      title: "Deactivate this supplier?",
      body: "You can show inactive suppliers again with the filter.",
      confirmLabel: "Deactivate",
      danger: true,
    });
    if (!ok) return;
    setBusy(true);
    try {
      await api(`/inventory/suppliers/${id}/`, { method: "DELETE" });
      setNote("Supplier deactivated");
      if (editId === id) resetForm();
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Deactivate failed");
    } finally {
      setBusy(false);
    }
  }

  async function reactivate(id: string) {
    setBusy(true);
    try {
      await api(`/inventory/suppliers/${id}/`, {
        method: "PATCH",
        body: { is_active: true },
      });
      setNote("Supplier reactivated");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Reactivate failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      {dialog}

      <p className="muted">
        Vendor master for purchases. Pick them on Receive instead of typing a name
        every time. Purchase orders come later.
      </p>
      {error ? <div className="error">{error}</div> : null}
      {note ? <p className="muted">{note}</p> : null}

      <section className="panel">
          <div className="admin-panel-head">
            <h2>Directory</h2>
            <div style={{ display: "flex", gap: "0.75rem", alignItems: "center", flexWrap: "wrap" }}>
              <label className="muted" style={{ display: "flex", gap: "0.4rem" }}>
                <input
                  type="checkbox"
                  checked={showInactive}
                  onChange={(e) => setShowInactive(e.target.checked)}
                />
                Show inactive
              </label>
              {rows.length > 0 ? (
                <AdminAction
                  type="button"
                  className="btn btn-primary"
                  icon="plus"
                  label="Add supplier"
                  showLabel
                  disabled={busy}
                  onClick={openAdd}
                />
              ) : null}
            </div>
          </div>
          {!loaded ? (
            <AdminListSkeleton />
          ) : rows.length === 0 ? (
            <AdminEmptyState
              icon="receive"
              title="No suppliers yet"
              description="Add vendors you buy from for receives and purchase orders."
              actionLabel="Add supplier"
              onAction={openAdd}
            />
          ) : (
            <div className="admin-card-grid" role="list" aria-label="Suppliers" style={{ marginTop: "0.75rem" }}>
              {rows.map((s) => (
                <article
                  key={s.id}
                  className={`admin-entity-card${editId === s.id ? " is-editing" : ""}`}
                  data-status={s.is_active ? "active" : "off"}
                  role="listitem"
                >
                  <div className="admin-entity-card-top">
                    <span className="admin-entity-card-icon" aria-hidden="true">
                      <AdminIcon name="team" />
                    </span>
                    <span className="admin-status" data-status={s.is_active ? "active" : "off"}>
                      {s.is_active ? "active" : "inactive"}
                    </span>
                  </div>
                  <div className="admin-entity-card-body">
                    <strong className="admin-entity-card-title">{s.name}</strong>
                    <span className="admin-entity-card-subtitle">{s.code || "No code"}</span>
                    {s.contact_person ? (
                      <span className="admin-entity-card-meta">{s.contact_person}</span>
                    ) : null}
                    {s.phone ? <span className="admin-entity-card-meta">{s.phone}</span> : null}
                    {s.gstin ? <span className="admin-entity-card-meta">GSTIN {s.gstin}</span> : null}
                  </div>
                  <div className="admin-entity-card-actions">
                    <AdminAction
                      type="button"
                      className="btn btn-ghost"
                      disabled={busy}
                      onClick={() => startEdit(s)}
                      icon="edit"
                      label={`Edit · ${s.name}`}
                    />
                    {s.is_active ? (
                      <AdminAction
                        type="button"
                        className="btn btn-ghost"
                        disabled={busy}
                        onClick={() => void deactivate(s.id)}
                        icon="power"
                        label={`Deactivate · ${s.name}`}
                      />
                    ) : (
                      <AdminAction
                        type="button"
                        className="btn btn-ghost"
                        disabled={busy}
                        onClick={() => void reactivate(s.id)}
                        icon="power"
                        label={`Reactivate · ${s.name}`}
                      />
                    )}
                  </div>
                </article>
              ))}
            </div>
          )}
        </section>

      <AdminDrawer
        open={formOpen}
        title={editId ? "Edit supplier" : "Add supplier"}
        onClose={resetForm}
        wide
      >
          <form onSubmit={onSubmit}>
            <div className="grid-2">
              <div className="field">
                <label htmlFor="name">Name</label>
                <input
                  id="name"
                  value={form.name}
                  onChange={(e) => setForm({ ...form, name: e.target.value })}
                  required
                  disabled={busy}
                  placeholder="Metro Cash & Carry"
                />
              </div>
              <div className="field">
                <label htmlFor="code">Code (optional)</label>
                <input
                  id="code"
                  value={form.code}
                  onChange={(e) => setForm({ ...form, code: e.target.value })}
                  disabled={busy}
                  placeholder="auto from name"
                />
              </div>
              <div className="field">
                <label htmlFor="phone">Phone</label>
                <input
                  id="phone"
                  value={form.phone}
                  onChange={(e) => setForm({ ...form, phone: e.target.value })}
                  disabled={busy}
                />
              </div>
              <div className="field">
                <label htmlFor="email">Email</label>
                <input
                  id="email"
                  type="email"
                  value={form.email}
                  onChange={(e) => setForm({ ...form, email: e.target.value })}
                  disabled={busy}
                />
              </div>
              <div className="field">
                <label htmlFor="gstin">GSTIN</label>
                <input
                  id="gstin"
                  value={form.gstin}
                  onChange={(e) => setForm({ ...form, gstin: e.target.value })}
                  disabled={busy}
                />
              </div>
              <div className="field">
                <label htmlFor="contact">Contact person</label>
                <input
                  id="contact"
                  value={form.contact_person}
                  onChange={(e) =>
                    setForm({ ...form, contact_person: e.target.value })
                  }
                  disabled={busy}
                />
              </div>
            </div>
            <div className="field">
              <label htmlFor="address">Address</label>
              <input
                id="address"
                value={form.address}
                onChange={(e) => setForm({ ...form, address: e.target.value })}
                disabled={busy}
              />
            </div>
            <div className="field">
              <label htmlFor="notes">Notes</label>
              <input
                id="notes"
                value={form.notes}
                onChange={(e) => setForm({ ...form, notes: e.target.value })}
                disabled={busy}
              />
            </div>
            <div style={{ display: "flex", gap: "0.5rem", marginTop: "0.75rem" }}>
              <AdminAction
                type="submit"
                className="btn btn-primary"
                disabled={busy}
                icon={editId ? "save" : "plus"}
                label={editId ? "Save supplier" : "Add supplier"}
                showLabel
              />
              <AdminAction
                type="button"
                className="btn btn-ghost"
                disabled={busy}
                onClick={resetForm}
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
