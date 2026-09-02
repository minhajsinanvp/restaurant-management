"use client";

import { FormEvent, useEffect, useState } from "react";
import { AdminGuard } from "@/components/admin/AdminGuard";
import { Offcanvas } from "@/components/admin/Offcanvas";
import { PasswordInput } from "@/components/PasswordInput";
import { apiFetch, unwrapList, type Paginated } from "@/lib/api";

type Staff = {
  id: string;
  name: string;
  username: string;
  is_active: boolean;
  duty?: string;
};

const DUTY_LABEL: Record<string, string> = {
  FLOOR: "Floor — take orders",
  SERVER: "Server — Served / Unserved",
  KITCHEN: "Kitchen — tickets only",
};

const emptyForm = { name: "", username: "", pin: "", duty: "FLOOR" };

export default function StaffPage() {
  const [staff, setStaff] = useState<Staff[]>([]);
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState(emptyForm);

  async function load() {
    setStaff(unwrapList(await apiFetch<Paginated<Staff> | Staff[]>("/staff/")));
  }

  useEffect(() => {
    load();
  }, []);

  async function addStaff(e: FormEvent) {
    e.preventDefault();
    await apiFetch("/staff/", { method: "POST", body: JSON.stringify(form) });
    setForm(emptyForm);
    setOpen(false);
    load();
  }

  async function toggleActive(id: string, isActive: boolean) {
    await apiFetch(`/staff/${id}/`, { method: "PATCH", body: JSON.stringify({ is_active: !isActive }) });
    load();
  }

  async function setDuty(id: string, duty: string) {
    await apiFetch(`/staff/${id}/`, { method: "PATCH", body: JSON.stringify({ duty }) });
    load();
  }

  return (
    <AdminGuard>
      <div className="page-head">
        <div>
          <h1>Staff</h1>
          <p>Floor takes orders · Server marks Served/Unserved · Kitchen sees tickets only</p>
        </div>
        <button
          className="btn btn-primary"
          type="button"
          onClick={() => {
            setForm(emptyForm);
            setOpen(true);
          }}
        >
          Add staff
        </button>
      </div>
      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>Name</th>
              <th>Username</th>
              <th>Duty</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {staff.map((s) => (
              <tr key={s.id}>
                <td>{s.name}</td>
                <td>{s.username}</td>
                <td>
                  <select
                    value={s.duty || "FLOOR"}
                    onChange={(e) => setDuty(s.id, e.target.value)}
                    aria-label={`Duty for ${s.name}`}
                  >
                    <option value="FLOOR">Floor</option>
                    <option value="SERVER">Server</option>
                    <option value="KITCHEN">Kitchen</option>
                  </select>
                </td>
                <td>
                  <div className="cat-toggle-cell">
                    <span className={`menu-avail-label${s.is_active ? " is-on" : ""}`}>
                      {s.is_active ? "Active" : "Inactive"}
                    </span>
                    <button
                      type="button"
                      className={`toggle${s.is_active ? " on" : ""}`}
                      aria-label={s.is_active ? `Deactivate ${s.name}` : `Activate ${s.name}`}
                      aria-pressed={s.is_active}
                      onClick={() => toggleActive(s.id, s.is_active)}
                    />
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Offcanvas open={open} title="Add staff member" onClose={() => setOpen(false)} onSubmit={addStaff} submitLabel="Add staff">
        <div className="field">
          <label>Full name</label>
          <input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="Arjun Kumar" required />
        </div>
        <div className="field">
          <label>Username</label>
          <input
            value={form.username}
            onChange={(e) => setForm({ ...form, username: e.target.value })}
            placeholder="arjun"
            autoCapitalize="none"
            required
          />
        </div>
        <div className="field">
          <label>Duty</label>
          <select value={form.duty} onChange={(e) => setForm({ ...form, duty: e.target.value })}>
            <option value="FLOOR">{DUTY_LABEL.FLOOR}</option>
            <option value="SERVER">{DUTY_LABEL.SERVER}</option>
            <option value="KITCHEN">{DUTY_LABEL.KITCHEN}</option>
          </select>
        </div>
        <div className="field">
          <label>PIN (4 digits)</label>
          <PasswordInput
            value={form.pin}
            onChange={(e) => setForm({ ...form, pin: e.target.value })}
            placeholder="••••"
            maxLength={4}
            inputMode="numeric"
            autoComplete="off"
            required
          />
        </div>
      </Offcanvas>
    </AdminGuard>
  );
}
