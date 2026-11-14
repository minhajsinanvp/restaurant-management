import { SETUP_STATE_LABELS, setupHeadline, type PrinterSetup } from "@/lib/printSetup";

/**
 * Printer setup checklist (print-jobs.md § Printer setup checklist): "All set" (green) or
 * "Setup 6 of 9 · 1 to do" + a thin bar, then the steps: Done (green tick), To do (amber + hint),
 * Not on this printer (grey). Read-only; the server works it out. Superadmin card + Admin → Printer.
 */
export function PrinterSetupChecklist({ id, setup }: { id: string; setup: PrinterSetup | null | undefined }) {
  const head = setupHeadline(setup);
  if (!setup || !head) return null;
  const listId = `${id}-setup-steps`;
  return (
    <div className="printer-setup" data-all-set={head.allSet}>
      <details className="printer-setup-details" open={!head.allSet}>
        <summary className="printer-setup-head">
          <span className="printer-setup-title">
            {head.allSet ? <span aria-hidden="true">✓ </span> : null}
            {head.text}
          </span>
          <span
            className="printer-setup-bar"
            role="progressbar"
            aria-label="Setup done"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={head.pct}
          >
            <span className="printer-setup-bar-fill" style={{ width: `${head.pct}%` }} />
          </span>
        </summary>
        <ul id={listId} className="printer-setup-steps">
          {setup.steps.map((step) => (
            <li key={step.key} className="printer-setup-step" data-state={step.state}>
              <span className="printer-setup-mark" aria-hidden="true">
                {step.state === "done" ? "✓" : step.state === "todo" ? "!" : "–"}
              </span>
              <span className="printer-setup-step-text">
                <span>
                  {step.label} <span className="printer-setup-state">· {SETUP_STATE_LABELS[step.state]}</span>
                </span>
                {step.state === "todo" && step.hint ? <span className="printer-setup-hint">{step.hint}</span> : null}
              </span>
            </li>
          ))}
        </ul>
      </details>
    </div>
  );
}
