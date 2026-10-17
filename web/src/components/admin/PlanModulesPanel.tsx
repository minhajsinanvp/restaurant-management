"use client";

import { AdminAction } from "@/components/admin/AdminAction";
import {
  MODULE_CATALOG,
  PRESETS,
  applyToggle,
  inferPreset,
  type ModuleKey,
  type ShopPreset,
} from "@/lib/admin/planModules";

type Props = {
  enabled: Set<ModuleKey> | ModuleKey[];
  onChange: (next: Set<ModuleKey>) => void;
  /** When true, small required modules cannot be turned off */
  lockSmallRequired?: boolean;
  idPrefix?: string;
};

function asSet(enabled: Set<ModuleKey> | ModuleKey[]): Set<ModuleKey> {
  return enabled instanceof Set ? new Set(enabled) : new Set(enabled);
}

export function PlanModulesPanel({
  enabled,
  onChange,
  lockSmallRequired = false,
  idPrefix = "mod",
}: Props) {
  const selected = asSet(enabled);
  const preset = inferPreset(selected);

  function setPreset(next: keyof typeof PRESETS) {
    onChange(new Set(PRESETS[next]));
  }

  function toggle(key: ModuleKey, on: boolean) {
    if (lockSmallRequired && !on) {
      const mod = MODULE_CATALOG.find((m) => m.key === key);
      if (mod?.requiredInSmall) return;
    }
    onChange(applyToggle(selected, key, on));
  }

  return (
    <div className="plan-modules-panel">
      <div className="plan-modules-presets">
        <AdminAction
          type="button"
          className={`btn ${preset === "small" ? "btn-primary" : "btn-ghost"}`}
          icon="restaurant"
          label="Small shop"
          showLabel
          onClick={() => setPreset("small")}
        />
        <AdminAction
          type="button"
          className={`btn ${preset === "counter" ? "btn-primary" : "btn-ghost"}`}
          icon="cash"
          label="Counter shop"
          showLabel
          onClick={() => setPreset("counter")}
        />
        <AdminAction
          type="button"
          className={`btn ${preset === "big" ? "btn-primary" : "btn-ghost"}`}
          icon="team"
          label="Big shop"
          showLabel
          onClick={() => setPreset("big")}
        />
        {preset === "custom" ? (
          <span className="admin-status" data-status="occupied">
            Custom
          </span>
        ) : null}
      </div>
      <p className="plan-modules-hint muted">
        Small = billing + kitchen screen. Counter = billing + KOT/bill printers
        (takeaway, no kitchen screen or tables). Big = all modules. Menu, staff,
        takeaway and KOT tickets are always on; shop admin only shows enabled
        modules.
      </p>
      <ul className="lines plan-module-list" aria-label="Plan modules">
        {MODULE_CATALOG.map((mod) => {
          const checked = selected.has(mod.key);
          const locked = Boolean(lockSmallRequired && mod.requiredInSmall && checked);
          const inputId = `${idPrefix}-${mod.key.replace(/\./g, "-")}`;
          return (
            <li key={mod.key} className="plan-module-row">
              <div className="plan-module-copy">
                <strong className="plan-module-title">{mod.label}</strong>
                <span className="muted plan-module-meta">
                  <code>{mod.key}</code>
                  {mod.dependsOn.length
                    ? ` · needs ${mod.dependsOn.join(", ")}`
                    : null}
                  {lockSmallRequired && mod.requiredInSmall ? " · always on" : null}
                </span>
              </div>
              <div className="plan-module-aside">
                <span
                  className="admin-status"
                  data-status={checked ? "active" : "off"}
                >
                  {checked ? "On" : "Off"}
                </span>
                <label className="plan-module-switch" htmlFor={inputId}>
                  <input
                    id={inputId}
                    type="checkbox"
                    role="switch"
                    checked={checked}
                    disabled={locked}
                    aria-checked={checked}
                    aria-label={`${mod.label} ${checked ? "enabled" : "disabled"}`}
                    onChange={(e) => toggle(mod.key, e.target.checked)}
                  />
                  <span className="plan-module-switch-track" aria-hidden="true">
                    <span className="plan-module-switch-thumb" />
                  </span>
                </label>
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

export type { ShopPreset };
