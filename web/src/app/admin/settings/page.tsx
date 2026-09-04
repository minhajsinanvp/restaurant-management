"use client";

import { FormEvent, useEffect, useState } from "react";
import { AdminGuard } from "@/components/admin/AdminGuard";
import { apiFetch } from "@/lib/api";

type Settings = {
  restaurant_name: string; phone: string | null; gstin: string | null;
  currency: string; tax_percent: number; kitchen_alert_minutes: number; address_line: string;
};

export default function SettingsPage() {
  const [settings, setSettings] = useState<Settings | null>(null);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    apiFetch<Settings>("/settings").then(setSettings);
  }, []);

  async function save(e: FormEvent) {
    e.preventDefault();
    if (!settings) return;
    const updated = await apiFetch<Settings>("/settings", {
      method: "PATCH",
      body: JSON.stringify(settings),
    });
    setSettings(updated);
    setSaved(true);
    setTimeout(() => setSaved(false), 2500);
  }

  if (!settings) return <AdminGuard><p className="meta-line">Loading…</p></AdminGuard>;

  return (
    <AdminGuard>
      <div className="page-head">
        <div><h1>Settings</h1><p>Restaurant profile and billing defaults.</p></div>
      </div>
      {saved ? <p className="banner-ok">Settings saved</p> : null}
      <form className="panel settings-form" onSubmit={save}>
        <div className="field"><label>Restaurant name</label><input value={settings.restaurant_name} onChange={(e) => setSettings({ ...settings, restaurant_name: e.target.value })} placeholder="Big Day Cafe" /></div>
        <div className="field"><label>Phone</label><input value={settings.phone || ""} onChange={(e) => setSettings({ ...settings, phone: e.target.value })} placeholder="+91 98765 43210" /></div>
        <div className="field"><label>Address</label><textarea rows={3} value={settings.address_line} onChange={(e) => setSettings({ ...settings, address_line: e.target.value })} placeholder="Street, city, state" /></div>
        <div className="field"><label>GSTIN</label><input value={settings.gstin || ""} onChange={(e) => setSettings({ ...settings, gstin: e.target.value })} placeholder="32AABCU9603R1ZM" /></div>
        <div className="field"><label>Tax %</label><input type="number" step="0.1" value={settings.tax_percent} onChange={(e) => setSettings({ ...settings, tax_percent: Number(e.target.value) })} placeholder="5" /></div>
        <div className="field">
          <label>Kitchen alert (minutes)</label>
          <input
            type="number"
            min={1}
            step={1}
            value={settings.kitchen_alert_minutes ?? 15}
            onChange={(e) =>
              setSettings({
                ...settings,
                kitchen_alert_minutes: Math.max(1, Number(e.target.value) || 15),
              })
            }
            placeholder="15"
          />
          <p className="meta-line" style={{ marginTop: 6 }}>
            After this time, kitchen tickets turn red and shake on staff boards until served.
          </p>
        </div>
        <button className="btn btn-primary" type="submit">Save settings</button>
      </form>
    </AdminGuard>
  );
}
