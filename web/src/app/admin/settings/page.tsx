"use client";

import { FormEvent, useEffect, useState } from "react";
import { AdminGuard } from "@/components/admin/AdminGuard";
import { useAppNotice } from "@/components/ui/useAppNotice";
import { apiFetch } from "@/lib/api";

type Settings = {
  restaurant_name: string;
  phone: string | null;
  gstin: string | null;
  currency: string;
  tax_percent: number;
  tax_inclusive: boolean;
  cgst_percent: number;
  sgst_percent: number;
  cgst_label: string;
  sgst_label: string;
  kitchen_alert_minutes: number;
  address_line: string;
};

function normalizeSettings(s: Partial<Settings> & { tax_percent?: number }): Settings {
  const cgst = Number(s.cgst_percent ?? (s.tax_percent ?? 5) / 2);
  const sgst = Number(s.sgst_percent ?? (s.tax_percent ?? 5) / 2);
  return {
    restaurant_name: s.restaurant_name || "Restaurant",
    phone: s.phone ?? null,
    gstin: s.gstin ?? null,
    currency: s.currency || "INR",
    tax_percent: Number(s.tax_percent ?? cgst + sgst),
    tax_inclusive: Boolean(s.tax_inclusive),
    cgst_percent: cgst,
    sgst_percent: sgst,
    cgst_label: s.cgst_label || "CGST",
    sgst_label: s.sgst_label || "SGST",
    kitchen_alert_minutes: s.kitchen_alert_minutes ?? 15,
    address_line: s.address_line || "",
  };
}

export default function SettingsPage() {
  const [settings, setSettings] = useState<Settings | null>(null);
  const { success, dialog } = useAppNotice();

  useEffect(() => {
    apiFetch<Settings>("/settings").then((s) => setSettings(normalizeSettings(s)));
  }, []);

  async function save(e: FormEvent) {
    e.preventDefault();
    if (!settings) return;
    const payload = {
      ...settings,
      tax_percent: Number(settings.cgst_percent) + Number(settings.sgst_percent),
    };
    const updated = await apiFetch<Settings>("/settings", {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
    setSettings(normalizeSettings(updated));
    success("Settings saved", "Restaurant profile and tax defaults updated.");
  }

  if (!settings) {
    return (
      <AdminGuard>
        <p className="meta-line">Loading…</p>
      </AdminGuard>
    );
  }

  const gstTotal = Number(settings.cgst_percent) + Number(settings.sgst_percent);

  return (
    <AdminGuard>
      {dialog}
      <div className="page-head">
        <div>
          <h1>Settings</h1>
          <p>Restaurant profile and invoice tax defaults.</p>
        </div>
      </div>
      <form className="panel settings-form" onSubmit={save}>
        <div className="field">
          <label>Restaurant name</label>
          <input
            value={settings.restaurant_name}
            onChange={(e) => setSettings({ ...settings, restaurant_name: e.target.value })}
            placeholder="Big Day Cafe"
          />
        </div>
        <div className="field">
          <label>Phone</label>
          <input
            value={settings.phone || ""}
            onChange={(e) => setSettings({ ...settings, phone: e.target.value })}
            placeholder="+91 98765 43210"
          />
        </div>
        <div className="field">
          <label>Address</label>
          <textarea
            rows={3}
            value={settings.address_line}
            onChange={(e) => setSettings({ ...settings, address_line: e.target.value })}
            placeholder="Street, city, state"
          />
        </div>
        <div className="field">
          <label>GSTIN</label>
          <input
            value={settings.gstin || ""}
            onChange={(e) => setSettings({ ...settings, gstin: e.target.value })}
            placeholder="32AABCU9603R1ZM"
          />
        </div>

        <fieldset className="settings-gst-block">
          <legend>Invoice tax (GST)</legend>
          <p className="meta-line" style={{ marginTop: 0 }}>
            Shown on bills like Taxable Value, GST Total, SGST, CGST, Net Total.
          </p>

          <div className="settings-gst-grid">
            <div className="field">
              <label>SGST label</label>
              <input
                value={settings.sgst_label}
                onChange={(e) => setSettings({ ...settings, sgst_label: e.target.value })}
                placeholder="SGST"
              />
            </div>
            <div className="field">
              <label>SGST %</label>
              <input
                type="number"
                step="0.1"
                min={0}
                value={settings.sgst_percent}
                onChange={(e) =>
                  setSettings({ ...settings, sgst_percent: Number(e.target.value) })
                }
                placeholder="2.5"
              />
            </div>
            <div className="field">
              <label>CGST label</label>
              <input
                value={settings.cgst_label}
                onChange={(e) => setSettings({ ...settings, cgst_label: e.target.value })}
                placeholder="CGST"
              />
            </div>
            <div className="field">
              <label>CGST %</label>
              <input
                type="number"
                step="0.1"
                min={0}
                value={settings.cgst_percent}
                onChange={(e) =>
                  setSettings({ ...settings, cgst_percent: Number(e.target.value) })
                }
                placeholder="2.5"
              />
            </div>
          </div>

          <div className="settings-gst-total">
            <span>GST Total</span>
            <strong>{gstTotal}%</strong>
          </div>

          <div className="field" style={{ marginTop: 10 }}>
            <label>Tax on menu prices</label>
            <div className="settings-tax-mode" role="group" aria-label="Tax mode">
              <button
                type="button"
                className={`settings-tax-chip${!settings.tax_inclusive ? " is-active" : ""}`}
                onClick={() => setSettings({ ...settings, tax_inclusive: false })}
              >
                Exclude
              </button>
              <button
                type="button"
                className={`settings-tax-chip${settings.tax_inclusive ? " is-active" : ""}`}
                onClick={() => setSettings({ ...settings, tax_inclusive: true })}
              >
                Include
              </button>
            </div>
            <p className="meta-line" style={{ marginTop: 6 }}>
              {settings.tax_inclusive
                ? "Menu prices already include GST. Net total matches item prices."
                : "GST is added on top of taxable value (like most dine-in invoices)."}
            </p>
          </div>
        </fieldset>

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
        <button className="btn btn-primary" type="submit">
          Save settings
        </button>
      </form>
    </AdminGuard>
  );
}
