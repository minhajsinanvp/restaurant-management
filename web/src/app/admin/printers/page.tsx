"use client";

import { FormEvent, useEffect, useState } from "react";
import { AdminGuard } from "@/components/admin/AdminGuard";
import { Offcanvas } from "@/components/admin/Offcanvas";
import { apiFetch, unwrapList, type Paginated } from "@/lib/api";
import { useAppNotice } from "@/components/ui/useAppNotice";

type Printer = { id: string; name: string; host: string | null; port: number; is_active: boolean };

const emptyForm = { name: "", host: "", port: "" };

export default function PrintersPage() {
  const [printers, setPrinters] = useState<Printer[]>([]);
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState(emptyForm);
  const { alert, dialog } = useAppNotice();

  async function load() {
    setPrinters(unwrapList(await apiFetch<Paginated<Printer> | Printer[]>("/printers/")));
  }

  useEffect(() => { load(); }, []);

  async function addPrinter(e: FormEvent) {
    e.preventDefault();
    await apiFetch("/printers/", {
      method: "POST",
      body: JSON.stringify({ name: form.name, host: form.host, port: Number(form.port) }),
    });
    setForm(emptyForm);
    setOpen(false);
    load();
  }

  async function testPrint(id: string) {
    await apiFetch(`/printers/${id}/test`, { method: "POST" });
    alert("Test print queued", "Stub printer received the job.");
  }

  return (
    <AdminGuard>
      <div className="page-head">
        <div><h1>Printers</h1><p>Kitchen and cashier thermal printers.</p></div>
        <button className="btn btn-primary" type="button" onClick={() => { setForm(emptyForm); setOpen(true); }}>Add printer</button>
      </div>
      <div className="table-wrap">
        <table className="data-table">
          <thead><tr><th>Name</th><th>Host</th><th>Port</th><th></th></tr></thead>
          <tbody>
            {printers.map((p) => (
              <tr key={p.id}>
                <td>{p.name}</td>
                <td>{p.host}</td>
                <td>{p.port}</td>
                <td><button className="btn btn-ghost" type="button" onClick={() => testPrint(p.id)}>Test</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Offcanvas open={open} title="Add printer" onClose={() => setOpen(false)} onSubmit={addPrinter} submitLabel="Add printer">
        <div className="field"><label>Name</label><input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="Kitchen Printer" required /></div>
        <div className="field"><label>Host IP</label><input value={form.host} onChange={(e) => setForm({ ...form, host: e.target.value })} placeholder="192.168.1.50" /></div>
        <div className="field"><label>Port</label><input value={form.port} onChange={(e) => setForm({ ...form, port: e.target.value })} placeholder="9100" inputMode="numeric" required /></div>
      </Offcanvas>
      {dialog}
    </AdminGuard>
  );
}
