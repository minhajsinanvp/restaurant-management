"use client";

import "@/styles/manager-pin.css";

import { useId, useRef } from "react";

import { POS_SHORTCUT_HELP, type ShortcutHelpRow } from "@/lib/ui/shortcuts";
import { useBackdropDismiss } from "@/lib/ui/useBackdropDismiss";
import { useDialog } from "@/lib/useDialog";

/** `?` / F1 overlay listing the POS keyboard shortcuts. */
export function ShortcutHelp({
  onClose,
  rows = POS_SHORTCUT_HELP,
}: {
  onClose: () => void;
  rows?: ShortcutHelpRow[];
}) {
  const titleId = useId();
  const cardRef = useRef<HTMLDivElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  useDialog(cardRef, onClose, { initialFocus: closeRef });
  const backdrop = useBackdropDismiss(onClose);

  return (
    <div className="mpin-backdrop" role="presentation" {...backdrop}>
      <div
        ref={cardRef}
        className="mpin-card is-wide"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
      >
        <h2 id={titleId} className="mpin-title">
          Keyboard shortcuts
        </h2>
        <p className="mpin-desc">
          For counter PCs with a keyboard. Letter keys never fire while you type in a field; F-keys
          work anywhere except inside an open sheet.
        </p>
        <table className="mpin-keys">
          <thead className="mpin-sr">
            <tr>
              <th scope="col">Keys</th>
              <th scope="col">Action</th>
              <th scope="col">Where</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={`${row.keys.join("+")}-${row.description}`}>
                <th scope="row">
                  {row.keys.map((k, i) => (
                    <span key={k}>
                      {i > 0 ? " " : null}
                      <kbd className="mpin-kbd">{k}</kbd>
                    </span>
                  ))}
                </th>
                <td>{row.description}</td>
                <td className="mpin-desc" style={{ margin: 0, whiteSpace: "nowrap" }}>
                  {row.where}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <div className="mpin-actions">
          <button ref={closeRef} type="button" className="mpin-btn is-primary" onClick={onClose} data-dialog-primary>
            Close
          </button>
        </div>
      </div>
    </div>
  );
}
