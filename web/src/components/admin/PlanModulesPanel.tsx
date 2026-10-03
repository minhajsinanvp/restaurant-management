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

  function setPreset(next: "small" | "big") {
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
      <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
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
          className={`btn ${preset === "big" ? "btn-primary" : "btn-ghost"}`}
          icon="team"
          label="Big shop"
          showLabel
          onClick={() => setPreset("big")}
        />
        {preset === "custom" ? (
          <span className="muted" style={{ alignSelf: "center" }}>
            Custom modules
          </span>
        ) : null}
      </div>
      <p className="muted" style={{ marginTop: "0.5rem" }}>
        Small includes billing + simple KOT. Disable a module to turn off connected
        ones automatically. You can still enable extras for any shop.
      </p>
      <ul
        className="plan-module-list"
        style={{ listStyle: "none", padding: 0, margin: "0.75rem 0 0" }}
      >
        {MODULE_CATALOG.map((mod) => {
          const checked = selected.has(mod.key);
          const locked = lockSmallRequired && mod.requiredInSmall;
          return (
            <li key={mod.key} style={{ marginBottom: "0.35rem" }}>
              <label
                htmlFor={`${idPrefix}-${mod.key}`}
                style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}
              >
                <input
                  id={`${idPrefix}-${mod.key}`}
                  type="checkbox"
                  checked={checked}
                  disabled={locked && checked}
                  onChange={(e) => toggle(mod.key, e.target.checked)}
                />
                <span>
                  {mod.label} <code className="muted">{mod.key}</code>
                  {mod.requiredInSmall ? (
                    <span className="muted"> · required for small</span>
                  ) : null}
                </span>
              </label>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

export type { ShopPreset };
