"use client";

import { useId, useState } from "react";

import { AdminDrawer } from "@/components/admin/AdminDrawer";
import { ApiError } from "@/lib/admin/api";
import { downloadCookTimesSheet, uploadCookTimesSheet, type SheetRowError } from "@/lib/admin/cookTimes";
import { saveBlob } from "@/lib/download";

/**
 * **Cook times sheet** (service-speed.md § 2): download every menu item in one Excel sheet,
 * type the minutes / Cooking time Yes-No, upload it back. All-or-nothing — a bad row is listed by
 * its number and nothing is saved.
 */
export function CookTimesSheet({
  open,
  onClose,
  onSaved,
}: {
  open: boolean;
  onClose: () => void;
  /** Items changed: reload the menu. */
  onSaved: () => void;
}) {
  const fileId = useId();
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState<"download" | "upload" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [rowErrors, setRowErrors] = useState<SheetRowError[]>([]);
  const [done, setDone] = useState<string | null>(null);

  function close() {
    if (busy) return;
    setFile(null);
    setError(null);
    setRowErrors([]);
    setDone(null);
    onClose();
  }

  async function download() {
    setBusy("download");
    setError(null);
    try {
      const got = await downloadCookTimesSheet();
      saveBlob(got.blob, got.filename || "meelmate-cook-times.xlsx");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not download the sheet");
    } finally {
      setBusy(null);
    }
  }

  async function upload() {
    if (!file) return;
    setBusy("upload");
    setError(null);
    setRowErrors([]);
    setDone(null);
    try {
      const res = await uploadCookTimesSheet(file);
      if (res.ok) {
        setDone(
          res.updated === 0
            ? "Nothing changed — the sheet matches the menu."
            : `Saved: ${res.updated} item${res.updated === 1 ? "" : "s"} updated${res.unchanged ? `, ${res.unchanged} unchanged` : ""}.`,
        );
        setFile(null);
        if (res.updated > 0) onSaved();
      } else {
        setError(`${res.message || "Some rows need fixing"} — nothing was saved.`);
        setRowErrors(res.errors);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not upload the sheet");
    } finally {
      setBusy(null);
    }
  }

  return (
    <AdminDrawer open={open} title="Cook times sheet" onClose={close}>
      <div className="cook-sheet">
        <ol className="cook-sheet__steps">
          <li>
            <strong>Download</strong> the sheet — every item on your menu, one row each.
            <button
              type="button"
              className="btn btn-secondary"
              disabled={busy !== null}
              onClick={() => void download()}
            >
              {busy === "download" ? "Preparing…" : "Download sheet (Excel)"}
            </button>
          </li>
          <li>
            In Excel, fill <strong>Minutes</strong> (how long the dish usually takes; blank = learn from sales) and
            <strong> Cooking time</strong> <em>Yes</em> / <em>No</em> (No for drinks, ready snacks, bottled
            water…). Keep the ID column as it is.
          </li>
          <li>
            <strong>Upload</strong> it back:
            <div className="cook-sheet__upload">
              <label className="sr-only" htmlFor={fileId}>
                Filled sheet (.xlsx or .csv)
              </label>
              <input
                id={fileId}
                type="file"
                accept=".xlsx,.csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,text/csv"
                disabled={busy !== null}
                onChange={(e) => {
                  setFile(e.target.files?.[0] ?? null);
                  setDone(null);
                  setError(null);
                  setRowErrors([]);
                }}
              />
              <button
                type="button"
                className="btn btn-primary"
                disabled={!file || busy !== null}
                onClick={() => void upload()}
              >
                {busy === "upload" ? "Uploading…" : "Upload"}
              </button>
            </div>
          </li>
        </ol>
        <p className="muted cook-sheet__note">
          After 30 days of sales the shop's own times take over (5 or more orders of a dish); typed minutes
          are used until then.
        </p>
        {done ? (
          <p className="cook-sheet__done" role="status">
            {done}
          </p>
        ) : null}
        {error ? (
          <div className="error" role="alert">
            {error}
          </div>
        ) : null}
        {rowErrors.length ? (
          <ul className="cook-sheet__errors" aria-label="Rows to fix">
            {rowErrors.map((e, i) => (
              <li key={`${e.row}-${i}`}>
                <strong>Row {e.row}</strong> — {e.message}
              </li>
            ))}
          </ul>
        ) : null}
      </div>
    </AdminDrawer>
  );
}
