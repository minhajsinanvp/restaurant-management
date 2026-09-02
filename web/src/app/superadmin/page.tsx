"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";
import { Offcanvas } from "@/components/admin/Offcanvas";
import { PasswordInput } from "@/components/PasswordInput";
import { ConfirmModal } from "@/components/superadmin/ConfirmModal";
import { SuperAdminGuard } from "@/components/superadmin/SuperAdminGuard";
import {
  Restaurant,
  superadminFetch,
  unwrapList,
  type Paginated,
} from "@/lib/superadmin-api";

const emptyForm = {
  name: "",
  slug: "",
  admin_username: "",
  admin_password: "",
  admin_name: "",
  phone: "",
  address: "",
  seed_demo: false,
};

export default function SuperAdminPage() {
  const [restaurants, setRestaurants] = useState<Restaurant[]>([]);
  const [open, setOpen] = useState(false);
  const [confirmCreate, setConfirmCreate] = useState(false);
  const [form, setForm] = useState(emptyForm);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  async function load() {
    const data = await superadminFetch<Paginated<Restaurant> | Restaurant[]>(
      "/superadmin/restaurants/",
    );
    setRestaurants(unwrapList(data));
  }

  useEffect(() => {
    load();
  }, []);

  async function createRestaurant(e: FormEvent) {
    e.preventDefault();
    setConfirmCreate(true);
  }

  async function submitCreate() {
    setError("");
    setSuccess("");
    try {
      const result = await superadminFetch<{ restaurant: Restaurant }>(
        "/superadmin/restaurants/",
        { method: "POST", body: JSON.stringify(form) },
      );
      setSuccess(`Created ${result.restaurant.name} (${result.restaurant.slug})`);
      setConfirmCreate(false);
      setOpen(false);
      setForm(emptyForm);
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create restaurant");
      setConfirmCreate(false);
    }
  }

  return (
    <SuperAdminGuard>
      <div className="page-head page-head-compact">
        <div>
          <p className="page-lede">Create and manage business accounts on the platform — restaurants, cafes, and similar venues.</p>
        </div>
        <button className="btn btn-primary" type="button" onClick={() => { setForm(emptyForm); setOpen(true); }}>
          Create account
        </button>
      </div>

      {success ? <p className="stat-hint" style={{ color: "var(--ok)" }}>{success}</p> : null}
      {error ? <p className="stat-hint" style={{ color: "var(--bad)" }}>{error}</p> : null}

      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>Name</th>
              <th>Code</th>
              <th>Status</th>
              <th>Staff</th>
              <th>Orders</th>
              <th>Created</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {restaurants.map((r) => (
              <tr key={r.id}>
                <td>{r.name}</td>
                <td className="mono">{r.slug}</td>
                <td>{r.is_active ? "Active" : "Suspended"}</td>
                <td>{r.staff_count}</td>
                <td>{r.order_count}</td>
                <td>{new Date(r.created_at).toLocaleDateString("en-IN")}</td>
                <td>
                  <Link className="btn btn-ghost" href={`/superadmin/restaurants/${r.id}`}>
                    Inspect
                  </Link>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <Offcanvas
        open={open}
        wide
        title="Create account"
        onClose={() => setOpen(false)}
        onSubmit={createRestaurant}
        submitLabel="Create account"
      >
        <div className="field">
          <label>Business name</label>
          <input
            value={form.name}
            onChange={(e) => setForm({ ...form, name: e.target.value, slug: form.slug || e.target.value.toLowerCase().replace(/\s+/g, "") })}
            placeholder="Sunrise Kitchen"
            required
          />
        </div>
        <div className="field">
          <label>Account code (slug)</label>
          <input
            value={form.slug}
            onChange={(e) => setForm({ ...form, slug: e.target.value.toLowerCase().replace(/\s+/g, "") })}
            required
            placeholder="sunrisekitchen"
          />
        </div>
        <div className="field">
          <label>Owner name</label>
          <input value={form.admin_name} onChange={(e) => setForm({ ...form, admin_name: e.target.value })} placeholder="Rajesh Kumar" required />
        </div>
        <div className="field">
          <label>Login username</label>
          <input value={form.admin_username} onChange={(e) => setForm({ ...form, admin_username: e.target.value })} placeholder="sunrise_owner" autoCapitalize="none" required />
        </div>
        <div className="field">
          <label>Login password</label>
          <PasswordInput
            value={form.admin_password}
            onChange={(e) => setForm({ ...form, admin_password: e.target.value })}
            placeholder="Min. 6 characters"
            minLength={6}
            autoComplete="new-password"
            required
          />
        </div>
        <div className="field">
          <label>Phone</label>
          <input value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })} placeholder="+91 98765 43210" />
        </div>
        <div className="field">
          <label>Address</label>
          <textarea rows={3} value={form.address} onChange={(e) => setForm({ ...form, address: e.target.value })} placeholder="Street, city, state" />
        </div>
        <label className="field-check">
          <input
            type="checkbox"
            checked={form.seed_demo}
            onChange={(e) => setForm({ ...form, seed_demo: e.target.checked })}
          />
          Seed demo menu, tables & printers
        </label>
      </Offcanvas>

      <ConfirmModal
        open={confirmCreate}
        title="Create account?"
        message={`Create "${form.name || "this account"}" with login "${form.admin_username || "…"}"? They can start using OrderMate immediately.`}
        confirmLabel="Create account"
        onCancel={() => setConfirmCreate(false)}
        onConfirm={submitCreate}
      />
    </SuperAdminGuard>
  );
}
