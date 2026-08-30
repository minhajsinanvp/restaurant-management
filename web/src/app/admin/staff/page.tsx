"use client";

import { FormEvent, useEffect, useState } from "react";
import { AdminGuard } from "@/components/admin/AdminGuard";
import { Offcanvas } from "@/components/admin/Offcanvas";
import { PasswordInput } from "@/components/PasswordInput";
import { apiFetch, unwrapList, type Paginated } from "@/lib/api";

type Staff = { id: string; name: string; username: string; active: boolean };

const emptyForm = { name: "", username: "", pin: "" };

export default function StaffPage() {
  const [staff, setStaff] = useState<Staff[]>([]);
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState(emptyForm);

  async function load() {
    setStaff(unwrapList(await apiFetch<Paginated<Staff> | Staff[]>("/staff/")));
  }

  useEffect(() => { load(); }, []);

  async function addStaff(e: FormEvent) {
    e.preventDefault();
    await apiFetch("/staff/", { method: "POST", body: JSON.stringify(form) });
    setForm(emptyForm);
    setOpen(false);
    load();
  }

  async function toggleActive(id: string, active: boolean) {
    await apiFetch(`/staff/${id}/`, { method: "PATCH", body: JSON.stringify({ active: !active }) });
    load();
  }

  return (
    <AdminGuard>
      <div className="page-head">
        <div><h1>Staff</h1><p>Floor staff log in on the mobile app with PIN.</p></div>
        <button className="btn btn-primary" type="button" onClick={() => { setForm(emptyForm); setOpen(true); }}>Add staff</button>
      </div>
      <div className="table-wrap">
        <table className="data-table">
          <thead><tr><th>Name</th><th>Username</th><th>Status</th><th></th></tr></thead>
          <tbody>
            {staff.map((s) => (
              <tr key={s.id}>
                <td>{s.name}</td>
                <td>{s.username}</td>
                <td>{s.active ? "Active" : "Inactive"}</td>
                <td><button className="btn btn-ghost" type="button" onClick={() => toggleActive(s.id, s.active)}>Toggle</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Offcanvas open={open} title="Add staff member" onClose={() => setOpen(false)} onSubmit={addStaff} submitLabel="Add staff">
        <div className="field"><label>Full name</label><input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="Arjun Kumar" required /></div>
        <div className="field"><label>Username</label><input value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} placeholder="arjun" autoCapitalize="none" required /></div>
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
