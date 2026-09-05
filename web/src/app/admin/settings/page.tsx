"use client";

import { FormEvent, useEffect, useState } from "react";
import { AdminGuard } from "@/components/admin/AdminGuard";
import { useAppNotice } from "@/components/ui/useAppNotice";
import { apiFetch } from "@/lib/api";

type PrinterOption = {
  id: string;
  name: string;
  purpose: string;
  host: string;
  online: boolean | null;
};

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
  idle_lock_minutes: number;
  discount_pin_percent: number;
  void_require_pin_after_kot: boolean;
  close_guard_unserved: boolean;
  invoice_prefix: string;
  fy_start_month: number;
  cash_rounding: string;
  paper_width_mm: number;
  printer_heartbeat_seconds: number;
  kot_printer: string | null;
  bill_printer: string | null;
  staff_bill_printer: string | null;
  print_fallback_enabled: boolean;
  print_fallback_to_cashier: boolean;
  staff_can_print_bill: boolean;
  training_mode: boolean;
  manager_pin_set: boolean;
  available_printers?: PrinterOption[];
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
    idle_lock_minutes: s.idle_lock_minutes ?? 10,
    discount_pin_percent: s.discount_pin_percent ?? 10,
    void_require_pin_after_kot: s.void_require_pin_after_kot ?? true,
    close_guard_unserved: s.close_guard_unserved ?? true,
    invoice_prefix: s.invoice_prefix || "",
    fy_start_month: s.fy_start_month ?? 4,
    cash_rounding: s.cash_rounding || "nearest_1",
    paper_width_mm: s.paper_width_mm ?? 80,
    printer_heartbeat_seconds: s.printer_heartbeat_seconds ?? 30,
    kot_printer: s.kot_printer ?? null,
    bill_printer: s.bill_printer ?? null,
    staff_bill_printer: s.staff_bill_printer ?? null,
    print_fallback_enabled: s.print_fallback_enabled ?? true,
    print_fallback_to_cashier: s.print_fallback_to_cashier ?? true,
    staff_can_print_bill: Boolean(s.staff_can_print_bill),
    training_mode: Boolean(s.training_mode),
    manager_pin_set: Boolean(s.manager_pin_set),
    available_printers: s.available_printers || [],
  };
}

export default function SettingsPage() {
  const [settings, setSettings] = useState<Settings | null>(null);
  const [managerPin, setManagerPin] = useState("");
  const { success, dialog } = useAppNotice();

  useEffect(() => {
    apiFetch<Settings>("/settings").then((s) => setSettings(normalizeSettings(s)));
  }, []);

  async function save(e: FormEvent) {
    e.preventDefault();
    if (!settings) return;
    const payload: Record<string, unknown> = {
      restaurant_name: settings.restaurant_name,
      phone: settings.phone,
      gstin: settings.gstin,
      currency: settings.currency,
      tax_percent: Number(settings.cgst_percent) + Number(settings.sgst_percent),
      tax_inclusive: settings.tax_inclusive,
      cgst_percent: settings.cgst_percent,
      sgst_percent: settings.sgst_percent,
      cgst_label: settings.cgst_label,
      sgst_label: settings.sgst_label,
      address_line: settings.address_line,
      discount_pin_percent: settings.discount_pin_percent,
      void_require_pin_after_kot: settings.void_require_pin_after_kot,
      close_guard_unserved: settings.close_guard_unserved,
      training_mode: settings.training_mode,
      kot_printer: settings.kot_printer || null,
      bill_printer: settings.bill_printer || null,
      staff_bill_printer: settings.staff_bill_printer || null,
      print_fallback_enabled: settings.print_fallback_enabled,
      print_fallback_to_cashier: settings.print_fallback_to_cashier,
      staff_can_print_bill: settings.staff_can_print_bill,
    };
    if (managerPin.trim().length === 4) {
      payload.manager_pin = managerPin.trim();
    }
    const updated = await apiFetch<Settings>("/settings", {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
    setSettings(normalizeSettings(updated));
    setManagerPin("");
    success("Settings saved", "Restaurant profile, tax, and floor controls updated.");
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
          <p>Restaurant profile, GST, floor controls, and print routing.</p>
        </div>
      </div>
      <form className="panel settings-form" onSubmit={save}>
        <div className="settings-columns">
          <div className="settings-col">
            <fieldset className="settings-gst-block">
              <legend>Restaurant</legend>
              <div className="settings-profile-grid">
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
                <div className="field settings-span-2">
                  <label>Address</label>
                  <input
                    value={settings.address_line}
                    onChange={(e) => setSettings({ ...settings, address_line: e.target.value })}
                    placeholder="Street, city, state"
                  />
                </div>
                <div className="field field-gstin">
                  <label htmlFor="gstin">GSTIN</label>
                  <input
                    id="gstin"
                    value={settings.gstin || ""}
                    onChange={(e) => setSettings({ ...settings, gstin: e.target.value })}
                    placeholder="32AABCU9603R1ZM"
                    maxLength={15}
                  />
                </div>
              </div>
            </fieldset>

            <fieldset className="settings-gst-block">
              <legend>Invoice tax (GST)</legend>
              <div className="settings-gst-rows">
                <div className="settings-gst-row">
                  <div className="field field-sm">
                    <label htmlFor="sgst-label">SGST label</label>
                    <input
                      id="sgst-label"
                      value={settings.sgst_label}
                      onChange={(e) => setSettings({ ...settings, sgst_label: e.target.value })}
                      placeholder="SGST"
                      maxLength={16}
                    />
                  </div>
                  <div className="field field-sm">
                    <label htmlFor="sgst-pct">SGST %</label>
                    <input
                      id="sgst-pct"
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
                  <div className="field field-sm">
                    <label htmlFor="cgst-label">CGST label</label>
                    <input
                      id="cgst-label"
                      value={settings.cgst_label}
                      onChange={(e) => setSettings({ ...settings, cgst_label: e.target.value })}
                      placeholder="CGST"
                      maxLength={16}
                    />
                  </div>
                  <div className="field field-sm">
                    <label htmlFor="cgst-pct">CGST %</label>
                    <input
                      id="cgst-pct"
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
              </div>
            </fieldset>
          </div>

          <div className="settings-col">
            <fieldset className="settings-gst-block">
              <legend>Floor &amp; fraud</legend>
              <div className="settings-floor-grid">
                <div className="field field-sm">
                  <label htmlFor="discount-pin">Discount PIN %</label>
                  <input
                    id="discount-pin"
                    type="number"
                    min={0}
                    step={0.5}
                    value={settings.discount_pin_percent}
                    onChange={(e) =>
                      setSettings({
                        ...settings,
                        discount_pin_percent: Math.max(0, Number(e.target.value) || 0),
                      })
                    }
                  />
                </div>
                <div className="field field-pin">
                  <label htmlFor="manager-pin">
                    Manager PIN {settings.manager_pin_set ? "(set)" : "(not set)"}
                  </label>
                  <input
                    id="manager-pin"
                    type="password"
                    inputMode="numeric"
                    maxLength={4}
                    value={managerPin}
                    onChange={(e) => setManagerPin(e.target.value.replace(/\D/g, "").slice(0, 4))}
                    placeholder="4 digits"
                    autoComplete="new-password"
                  />
                </div>
              </div>
              <div className="settings-print-toggles" style={{ marginTop: 10 }}>
                <label className="field-check">
                  <input
                    type="checkbox"
                    checked={settings.void_require_pin_after_kot}
                    onChange={(e) =>
                      setSettings({ ...settings, void_require_pin_after_kot: e.target.checked })
                    }
                  />
                  <span>PIN to void after KOT</span>
                </label>
                <label className="field-check">
                  <input
                    type="checkbox"
                    checked={settings.close_guard_unserved}
                    onChange={(e) =>
                      setSettings({ ...settings, close_guard_unserved: e.target.checked })
                    }
                  />
                  <span>Guard close if unserved</span>
                </label>
                <label className="field-check">
                  <input
                    type="checkbox"
                    checked={settings.training_mode}
                    onChange={(e) =>
                      setSettings({ ...settings, training_mode: e.target.checked })
                    }
                  />
                  <span>Training mode</span>
                </label>
              </div>
            </fieldset>

            <fieldset className="settings-gst-block settings-print-block">
              <legend>Print routing</legend>
              <div className="settings-print-layout">
                <div className="settings-print-cards">
                  <div className="settings-print-card">
                    <strong className="settings-print-card-title">Staff / KOT</strong>
                    <div className="field">
                      <label htmlFor="settings-kot-printer">Printer</label>
                      <select
                        id="settings-kot-printer"
                        value={settings.kot_printer || ""}
                        onChange={(e) =>
                          setSettings({ ...settings, kot_printer: e.target.value || null })
                        }
                      >
                        <option value="">Auto</option>
                        {(settings.available_printers || []).map((p) => (
                          <option key={p.id} value={p.id}>
                            {p.name}
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>
                  <div className="settings-print-card">
                    <strong className="settings-print-card-title">Cashier / bill</strong>
                    <div className="field">
                      <label htmlFor="settings-bill-printer">Printer</label>
                      <select
                        id="settings-bill-printer"
                        value={settings.bill_printer || ""}
                        onChange={(e) =>
                          setSettings({ ...settings, bill_printer: e.target.value || null })
                        }
                      >
                        <option value="">Auto</option>
                        {(settings.available_printers || []).map((p) => (
                          <option key={p.id} value={p.id}>
                            {p.name}
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>
                  <div className="settings-print-card">
                    <strong className="settings-print-card-title">Staff bill</strong>
                    <div className="field">
                      <label htmlFor="settings-staff-bill-printer">Printer</label>
                      <select
                        id="settings-staff-bill-printer"
                        value={settings.staff_bill_printer || ""}
                        disabled={!settings.staff_can_print_bill}
                        onChange={(e) =>
                          setSettings({
                            ...settings,
                            staff_bill_printer: e.target.value || null,
                          })
                        }
                      >
                        <option value="">Same as cashier</option>
                        {(settings.available_printers || []).map((p) => (
                          <option key={p.id} value={p.id}>
                            {p.name}
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>
                </div>
                <div className="settings-print-toggles">
                  <strong className="settings-print-card-title">Options</strong>
                  <label className="field-check">
                    <input
                      type="checkbox"
                      checked={settings.print_fallback_enabled}
                      onChange={(e) =>
                        setSettings({ ...settings, print_fallback_enabled: e.target.checked })
                      }
                    />
                    <span>Fallback if offline</span>
                  </label>
                  <label className="field-check">
                    <input
                      type="checkbox"
                      checked={settings.print_fallback_to_cashier}
                      disabled={!settings.print_fallback_enabled}
                      onChange={(e) =>
                        setSettings({
                          ...settings,
                          print_fallback_to_cashier: e.target.checked,
                        })
                      }
                    />
                    <span>KOT → cashier OK</span>
                  </label>
                  <label className="field-check">
                    <input
                      type="checkbox"
                      checked={settings.staff_can_print_bill}
                      onChange={(e) =>
                        setSettings({ ...settings, staff_can_print_bill: e.target.checked })
                      }
                    />
                    <span>Staff print bill</span>
                  </label>
                </div>
              </div>
            </fieldset>
          </div>
        </div>

        <div className="settings-save-row">
          <button className="btn btn-primary" type="submit">
            Save settings
          </button>
        </div>
      </form>
    </AdminGuard>
  );
}
