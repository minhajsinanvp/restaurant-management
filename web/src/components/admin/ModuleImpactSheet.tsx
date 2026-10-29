"use client";

import "@/styles/manager-pin.css";

import { useEffect, useId, useRef } from "react";

import {
  coreWarning,
  keptText,
  moduleNames,
  type ModuleCatalog,
  type ModuleImpact,
  type ModuleScreens,
} from "@/lib/admin/planModules";
import { useBackdropDismiss } from "@/lib/ui/useBackdropDismiss";
import { useDialog } from "@/lib/useDialog";

export type ModuleImpactMode = "switch" | "preset" | "save";

type Props = {
  mode: ModuleImpactMode;
  title: string;
  catalog: ModuleCatalog;
  impact: ModuleImpact;
  /** The switch that was clicked (left out of the "Also turns …" chips). */
  primaryKey?: string;
  /** An existing shop: the server preview fills "Stop first". */
  checksShop: boolean;
  checking: boolean;
  checkError: string | null;
  confirmLabel: string;
  danger: boolean;
  confirmDisabled?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
};

function Chips({
  catalog,
  keys,
  tone,
}: {
  catalog: ModuleCatalog;
  keys: string[];
  tone: "on" | "off";
}) {
  return (
    <ul className="plan-impact-chips">
      {moduleNames(catalog.catalog, keys).map((name, i) => (
        <li key={keys[i]} className={`plan-impact-chip is-${tone}`}>
          {name}
        </li>
      ))}
    </ul>
  );
}

function ScreenLines({ screens }: { screens: ModuleScreens[] }) {
  if (screens.length === 1) {
    return (
      <ul className="plan-impact-list">
        {screens[0].affects.map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>
    );
  }
  return (
    <ul className="plan-impact-list">
      {screens.map((s) => (
        <li key={s.key}>
          <strong>{s.label}:</strong> {s.affects.join("; ")}
        </li>
      ))}
    </ul>
  );
}

/**
 * What a module change does, before it happens (plan-modules.md § Cascade, Stop-first
 * checks, Notes). Used for one switch, a preset and the Modules tab save summary.
 * Self-contained look of the other confirm sheets (manager-pin.css); a bottom sheet on
 * phones. Esc / backdrop cancel, Tab stays inside, focus returns to the opener.
 */
export function ModuleImpactSheet({
  mode,
  title,
  catalog,
  impact,
  primaryKey,
  checksShop,
  checking,
  checkError,
  confirmLabel,
  danger,
  confirmDisabled = false,
  onConfirm,
  onCancel,
}: Props) {
  const titleId = useId();
  const bodyId = useId();
  const sheetRef = useRef<HTMLDivElement>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);
  const confirmRef = useRef<HTMLButtonElement>(null);
  // Risky or not-yet-possible confirms start on Cancel so a stray Enter is safe.
  useDialog(sheetRef, onCancel, {
    initialFocus: danger || confirmDisabled ? cancelRef : confirmRef,
  });
  const backdrop = useBackdropDismiss(onCancel);
  // Focusing Cancel at the foot scrolls a tall sheet to its end; open it at the title.
  useEffect(() => {
    if (sheetRef.current) sheetRef.current.scrollTop = 0;
  }, []);

  const banner = coreWarning(catalog.catalog, impact.coreOff);
  const alsoOff = impact.turnOff.filter((k) => k !== primaryKey);
  const alsoOn = impact.turnOn.filter((k) => k !== primaryKey);
  const kept = keptText(impact.counts);
  const showScreens = mode !== "preset";
  const goodToKnow = mode !== "preset" && (impact.notes.length > 0 || !!kept);

  return (
    <div className="mpin-backdrop" role="presentation" {...backdrop}>
      <div
        ref={sheetRef}
        className="mpin-card is-sheet is-wide plan-impact"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={bodyId}
        tabIndex={-1}
      >
        <h2 id={titleId} className="mpin-title">
          {title}
        </h2>
        <div id={bodyId} className="mpin-body plan-impact-body">
          {banner ? (
            <p className="plan-impact-banner" role="alert">
              {banner}
            </p>
          ) : null}

          {mode === "switch" ? (
            <>
              {alsoOff.length ? (
                <section className="plan-impact-section">
                  <h3>Also turns off</h3>
                  <Chips catalog={catalog} keys={alsoOff} tone="off" />
                </section>
              ) : null}
              {alsoOn.length ? (
                <section className="plan-impact-section">
                  <h3>Also turns on (needed)</h3>
                  <Chips catalog={catalog} keys={alsoOn} tone="on" />
                </section>
              ) : null}
            </>
          ) : (
            <>
              {impact.turnOn.length ? (
                <section className="plan-impact-section">
                  <h3>{mode === "save" ? "Turning on" : "Turns on"}</h3>
                  <Chips catalog={catalog} keys={impact.turnOn} tone="on" />
                </section>
              ) : null}
              {impact.turnOff.length ? (
                <section className="plan-impact-section">
                  <h3>{mode === "save" ? "Turning off" : "Turns off"}</h3>
                  <Chips catalog={catalog} keys={impact.turnOff} tone="off" />
                </section>
              ) : null}
            </>
          )}

          {showScreens && impact.screensOff.length ? (
            <section className="plan-impact-section">
              <h3>Disappears for this shop</h3>
              <ScreenLines screens={impact.screensOff} />
            </section>
          ) : null}
          {showScreens && impact.screensOn.length ? (
            <section className="plan-impact-section">
              <h3>Appears for this shop</h3>
              <ScreenLines screens={impact.screensOn} />
            </section>
          ) : null}

          {checksShop && (checking || checkError || impact.blockers.length) ? (
            <section className="plan-impact-section">
              <h3>Stop first (save is blocked until done)</h3>
              {checking ? (
                <p className="plan-impact-muted" role="status">
                  Checking this shop…
                </p>
              ) : checkError ? (
                <p className="plan-impact-warn" role="status">
                  Could not check this shop: {checkError} Save checks again.
                </p>
              ) : (
                <ul className="plan-impact-list plan-impact-blockers">
                  {impact.blockers.map((b) => (
                    <li key={`${b.key}:${b.code}`}>{b.message}</li>
                  ))}
                </ul>
              )}
            </section>
          ) : null}

          {goodToKnow ? (
            <section className="plan-impact-section">
              <h3>Good to know</h3>
              <ul className="plan-impact-list">
                {impact.notes.map((n) => (
                  <li key={`${n.key}:${n.message}`}>{n.message}</li>
                ))}
                {kept ? <li>{kept}</li> : null}
              </ul>
            </section>
          ) : null}

          {impact.turnOff.length ? (
            <p className="plan-impact-muted">
              Nothing is deleted. Turn it back on and the data comes back.
            </p>
          ) : null}
        </div>
        <div className="mpin-actions">
          <button
            ref={cancelRef}
            type="button"
            className="mpin-btn is-ghost"
            onClick={onCancel}
          >
            Cancel
          </button>
          <button
            ref={confirmRef}
            type="button"
            className={`mpin-btn is-primary${danger ? " is-danger" : ""}`}
            onClick={onConfirm}
            disabled={confirmDisabled}
            data-dialog-primary
          >
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}
