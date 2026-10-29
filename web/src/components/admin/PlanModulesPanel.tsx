"use client";

import { useEffect, useId, useRef, useState } from "react";

import { ModuleImpactSheet } from "@/components/admin/ModuleImpactSheet";
import { ApiError } from "@/lib/admin/api";
import {
  applyToggle,
  areaGroups,
  buildImpact,
  describePreset,
  needsText,
  presetLabel,
  sameModules,
  type CatalogModule,
  type ModuleCatalog,
  type ModulePreview,
} from "@/lib/admin/planModules";
import type { ModuleCatalogState } from "@/lib/admin/useModuleCatalog";

type Props = {
  /** `useModuleCatalog()` of the page (the page also needs the catalog for Save). */
  catalogState: ModuleCatalogState;
  enabled: Set<string>;
  onChange: (next: Set<string>) => void;
  /**
   * Existing shop: the server preview (blockers, notes, kept counts) for every popup, and
   * presets confirm too. Left out on the new-shop form (no shop to check yet).
   */
  loadPreview?: (features: string[]) => Promise<ModulePreview>;
  disabled?: boolean;
  idPrefix?: string;
};

type PendingInput =
  | { kind: "switch"; key: string; on: boolean; after: Set<string> }
  | { kind: "preset"; code: string; after: Set<string> };

type Pending = PendingInput & { id: number };

type Check = { id: number; loading: boolean; data: ModulePreview | null; error: string | null };

/**
 * Superadmin → shop → Modules (plan-modules.md): presets, five area cards of switches,
 * and an impact popup before any switch changes the draft. Nothing is saved here; the
 * page saves the draft.
 */
export function PlanModulesPanel({
  catalogState,
  enabled,
  onChange,
  loadPreview,
  disabled = false,
  idPrefix = "mod",
}: Props) {
  const { catalog, error, reload } = catalogState;

  if (!catalog) {
    return (
      <div className="plan-modules-panel">
        {error ? (
          <div className="error" role="alert">
            {error}{" "}
            <button type="button" className="btn btn-ghost" onClick={reload}>
              Try again
            </button>
          </div>
        ) : (
          <p className="muted" role="status">
            Loading modules…
          </p>
        )}
      </div>
    );
  }

  if (!catalog.catalog.length) {
    return (
      <div className="plan-modules-panel">
        <p className="muted">No modules to switch yet.</p>
      </div>
    );
  }

  return (
    <ModulesBoard
      catalog={catalog}
      enabled={enabled}
      onChange={onChange}
      loadPreview={loadPreview}
      disabled={disabled}
      idPrefix={idPrefix}
    />
  );
}

function ModulesBoard({
  catalog,
  enabled,
  onChange,
  loadPreview,
  disabled,
  idPrefix,
}: Omit<Props, "catalogState"> & { catalog: ModuleCatalog; disabled: boolean; idPrefix: string }) {
  const presetsLabelId = useId();
  const [pending, setPending] = useState<Pending | null>(null);
  const [check, setCheck] = useState<Check | null>(null);
  const seq = useRef(0);

  // Forget an in-flight preview when the board goes away.
  useEffect(
    () => () => {
      seq.current += 1;
    },
    [],
  );

  const known = new Set(catalog.catalog.map((m) => m.key));
  const selected = new Set([...enabled].filter((k) => known.has(k)));
  const described = describePreset(catalog, selected);
  const presetCodes = Object.keys(catalog.presets);

  function open(next: PendingInput) {
    seq.current += 1;
    const id = seq.current;
    setPending({ ...next, id });
    if (!loadPreview) {
      setCheck(null);
      return;
    }
    setCheck({ id, loading: true, data: null, error: null });
    loadPreview([...next.after]).then(
      (data) => {
        if (seq.current === id) setCheck({ id, loading: false, data, error: null });
      },
      (err: unknown) => {
        if (seq.current !== id) return;
        setCheck({
          id,
          loading: false,
          data: null,
          error: err instanceof ApiError ? err.message : "Please try again.",
        });
      },
    );
  }

  function close() {
    seq.current += 1;
    setPending(null);
    setCheck(null);
  }

  function confirm() {
    if (pending) onChange(new Set(pending.after));
    close();
  }

  function toggle(mod: CatalogModule) {
    const on = !selected.has(mod.key);
    open({ kind: "switch", key: mod.key, on, after: applyToggle(catalog.catalog, selected, mod.key, on) });
  }

  function pickPreset(code: string) {
    const after = new Set(catalog.presets[code] ?? []);
    if (sameModules(after, selected)) return;
    // New shop: nothing to lose yet, so a preset applies at once.
    if (!loadPreview) {
      onChange(after);
      return;
    }
    open({ kind: "preset", code, after });
  }

  function renderRow(mod: CatalogModule) {
    const on = selected.has(mod.key);
    const base = `${idPrefix}-${mod.key.replace(/\./g, "-")}`;
    const needs = needsText(catalog.catalog, mod);
    const describedBy = [mod.core ? `${base}-core` : "", needs ? `${base}-needs` : ""]
      .filter(Boolean)
      .join(" ");
    return (
      <li key={mod.key} className={`plan-area-row${on ? "" : " is-off"}`}>
        <button
          id={base}
          type="button"
          role="switch"
          aria-checked={on}
          aria-describedby={describedBy || undefined}
          className="plan-module-toggle"
          disabled={disabled}
          onClick={() => toggle(mod)}
        >
          <span className="plan-module-switch-track" aria-hidden="true">
            <span className="plan-module-switch-thumb" />
          </span>
          <span className="plan-module-name">{mod.label}</span>
        </button>
        {mod.core ? (
          <span id={`${base}-core`} className="plan-module-core">
            core
          </span>
        ) : null}
        {needs ? (
          <span id={`${base}-needs`} className="plan-module-needs">
            {needs}
          </span>
        ) : null}
      </li>
    );
  }

  let sheet = null;
  if (pending) {
    const preview = check && check.id === pending.id ? check : null;
    const impact = buildImpact(catalog, selected, pending.after, preview?.data ?? null);
    const risky = impact.coreOff.length > 0;
    if (pending.kind === "switch") {
      const label = catalog.catalog.find((m) => m.key === pending.key)?.label ?? pending.key;
      sheet = (
        <ModuleImpactSheet
          key={pending.id}
          mode="switch"
          title={`Turn ${pending.on ? "on" : "off"} ${label}?`}
          catalog={catalog}
          impact={impact}
          primaryKey={pending.key}
          checksShop={!!loadPreview}
          checking={!!preview?.loading}
          checkError={preview?.error ?? null}
          confirmLabel={pending.on ? "Turn on" : risky ? "Turn off anyway" : "Turn off"}
          danger={risky}
          onConfirm={confirm}
          onCancel={close}
        />
      );
    } else {
      const label = presetLabel(pending.code, catalog);
      sheet = (
        <ModuleImpactSheet
          key={pending.id}
          mode="preset"
          title={`Use the ${label} preset?`}
          catalog={catalog}
          impact={impact}
          checksShop={!!loadPreview}
          checking={!!preview?.loading}
          checkError={preview?.error ?? null}
          confirmLabel={risky ? `Use ${label} anyway` : `Use ${label}`}
          danger={risky}
          onConfirm={confirm}
          onCancel={close}
        />
      );
    }
  }

  return (
    <div className="plan-modules-panel">
      {sheet}
      <div className="plan-modules-head">
        <div className="plan-modules-presets" role="group" aria-labelledby={presetsLabelId}>
          <span id={presetsLabelId} className="plan-modules-presets-label">
            Presets
          </span>
          {presetCodes.map((code) => {
            const active = described.preset === code;
            return (
              <button
                key={code}
                type="button"
                className={`btn ${active ? "btn-primary" : "btn-ghost"} plan-preset-btn`}
                aria-pressed={active}
                disabled={disabled}
                onClick={() => pickPreset(code)}
              >
                {presetLabel(code, catalog)}
                {code === catalog.default_preset ? (
                  <span className="plan-preset-hint"> (new shop default)</span>
                ) : null}
              </button>
            );
          })}
        </div>
        <p className="plan-modules-summary" aria-live="polite">
          <span>
            {selected.size} of {catalog.catalog.length} on
          </span>
          <span
            className="admin-status"
            data-status={described.base ? "active" : "occupied"}
          >
            {described.label}
          </span>
        </p>
      </div>

      <div className="plan-area-grid">
        {areaGroups(catalog).map(({ area, modules }) => {
          const headId = `${idPrefix}-area-${area.key}`;
          return (
            <section key={area.key} className="plan-area-card" aria-labelledby={headId}>
              <h3 id={headId} className="plan-area-title">
                {area.label}
              </h3>
              <ul className="plan-area-list">{modules.map(renderRow)}</ul>
            </section>
          );
        })}
      </div>

      <p className="plan-modules-hint muted">
        Always on, no switch: Dashboard, Setup checklist, Account (password and PIN).{" "}
        <span className="plan-module-core">core</span> = basic shop set. Turning one off
        shows a red warning.
      </p>
    </div>
  );
}
