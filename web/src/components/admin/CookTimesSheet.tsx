"use client";

import { useId, useState } from "react";

import { AdminDrawer } from "@/components/admin/AdminDrawer";
import { ApiError, type DownloadedFile } from "@/lib/admin/api";
import type { SheetResult, SheetRowError } from "@/lib/admin/cookTimes";
import { saveBlob } from "@/lib/download";
import { fieldErrorsFrom } from "@/lib/shopProfile";

/** A refused call: the `file` field error when the file itself is wrong, else the message (with Ref). */
function sheetErrorText(err: unknown, fallback: string): string {
  if (!(err instanceof ApiError)) return fallback;
  const fileError = fieldErrorsFrom(err.details).file;
  if (fileError) return err.requestId ? `${fileError} (Ref: ${err.requestId})` : fileError;
  return err.message;
}

/**
 * **Cook times sheet** (service-speed.md § Sheet): download every menu item of a shop in one Excel
 * sheet, type the minutes / Cooking time Yes-No, upload it back. All-or-nothing — a bad row is
 * listed by its number and nothing is saved. Superadmin only since 2026-10-29 (`OpsCookTimes`
 * passes the shop's ops `download` / `upload`).
 */
export function CookTimesSheet({
  open,
  onClose,
  onSaved,
  download: downloadSheet,
  upload: uploadSheet,
}: {
  open: boolean;
  onClose: () => void;
  /** Items changed: reload the list. */
  onSaved: () => void;
  download: () => Promise<DownloadedFile>;
  upload: (file: File) => Promise<SheetResult>;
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
      const got = await downloadSheet();
      saveBlob(got.blob, got.filename || "meelmate-cook-times.xlsx");
    } catch (err) {
      setError(sheetErrorText(err, "Could not download the sheet"));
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
      const res = await uploadSheet(file);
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
      setError(sheetErrorText(err, "Could not upload the sheet"));
    } finally {
      setBusy(null);
    }
  }

  return (
    <AdminDrawer open={open} title="Cook times sheet" onClose={close}>
      <div className="cook-sheet">
        <ol className="cook-sheet__steps">
          <li>
            <span>
              <strong>Download</strong> the sheet — every item on the shop's menu, one row each.
            </span>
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
            <span>
              In Excel, fill <strong>Minutes</strong> (how long the dish usually takes; blank = learn from sales) and
              <strong> Cooking time</strong> <em>Yes</em> / <em>No</em> (No for drinks, ready snacks, bottled
              water…). Keep the ID column as it is.
            </span>
          </li>
          <li>
            <span>
              <strong>Upload</strong> it back:
            </span>
            <div className="cook-sheet__upload">
              <label htmlFor={fileId}>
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
          The shop's own times take over once a dish has 5 or more kitchen-timed orders in the last 30 days;
          typed minutes are used until then.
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
