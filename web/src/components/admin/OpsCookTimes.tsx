"use client";

import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { CookTimesSheet } from "@/components/admin/CookTimesSheet";
import { ApiError } from "@/lib/admin/api";
import {
  COOK_MINUTES_MAX,
  cookMinutesError,
  cookMinutesInput,
  cookMinutesValue,
  cookTimeLabel,
  downloadOpsCookTimesSheet,
  learnedLabel,
  loadOpsCookTimes,
  patchOpsCookTime,
  uploadOpsCookTimesSheet,
  type OpsCookTimeItem,
  type OpsCookTimes as OpsCookTimesData,
} from "@/lib/admin/cookTimes";
import { saveBlob } from "@/lib/download";
import { fieldErrorsFrom } from "@/lib/shopProfile";

/** The server's words for a refused change: the field's own error when it sent one, with the Ref. */
function errorText(err: unknown, fallback: string, field?: string): string {
  if (!(err instanceof ApiError)) return fallback;
  const fieldError = field ? fieldErrorsFrom(err.details)[field] : undefined;
  if (fieldError) return err.requestId ? `${fieldError} (Ref: ${err.requestId})` : fieldError;
  return err.message;
}

function withoutKey<T>(rec: Record<string, T>, key: string): Record<string, T> {
  if (!(key in rec)) return rec;
  const next = { ...rec };
  delete next[key];
  return next;
}

/**
 * Superadmin → shop → **Cook times** (service-speed.md § Superadmin cook times, 2026-10-29): per
 * menu item the Cooking time switch (saves at once) and the normal minutes (blank = learn from
 * sales), plus the Excel sheet. The shop owner doesn't see it; Admin → Menu no longer changes it.
 */
export function OpsCookTimes({ shopId }: { shopId: string }) {
  const [data, setData] = useState<OpsCookTimesData | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  /** Minutes box text per item while it differs from the saved value. */
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  /** The last refused change per item (switch or minutes). */
  const [rowErrors, setRowErrors] = useState<Record<string, string>>({});
  const [switching, setSwitching] = useState<Set<string>>(() => new Set());
  const [savingMinutes, setSavingMinutes] = useState<Set<string>>(() => new Set());
  const [note, setNote] = useState<string | null>(null);
  const [sheetOpen, setSheetOpen] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const loadSeq = useRef(0);

  const load = useCallback(async () => {
    const seq = ++loadSeq.current;
    setLoading(true);
    setLoadError(null);
    try {
      const got = await loadOpsCookTimes(shopId);
      if (seq !== loadSeq.current) return;
      setData(got);
      setDrafts({});
      setRowErrors({});
    } catch (err) {
      if (seq === loadSeq.current) setLoadError(errorText(err, "Could not load cook times"));
    } finally {
      if (seq === loadSeq.current) setLoading(false);
    }
  }, [shopId]);

  useEffect(() => {
    void load();
    return () => {
      // A late answer for an old shop / unmounted tab is dropped.
      loadSeq.current += 1;
    };
  }, [load]);

  function putRow(row: OpsCookTimeItem) {
    setData((prev) => (prev ? { ...prev, items: prev.items.map((i) => (i.id === row.id ? row : i)) } : prev));
  }

  function setCookingOn(id: string, on: boolean) {
    setData((prev) =>
      prev ? { ...prev, items: prev.items.map((i) => (i.id === id ? { ...i, cooking_time: on } : i)) } : prev,
    );
  }

  /** One tap, saves at once; turned back and the reason shown when refused. */
  async function toggleCooking(item: OpsCookTimeItem, on: boolean) {
    setSwitching((prev) => new Set(prev).add(item.id));
    setRowErrors((prev) => withoutKey(prev, item.id));
    setNote(null);
    setCookingOn(item.id, on);
    try {
      const row = await patchOpsCookTime(shopId, item.id, { cooking_time: on });
      putRow(row);
      setNote(on ? `${item.name}: cooking time on.` : `${item.name}: no cooking time (left out of kitchen time).`);
    } catch (err) {
      setCookingOn(item.id, !on);
      setRowErrors((prev) => ({ ...prev, [item.id]: errorText(err, "Could not change cooking time", "cooking_time") }));
    } finally {
      setSwitching((prev) => {
        const next = new Set(prev);
        next.delete(item.id);
        return next;
      });
    }
  }

  async function saveMinutes(e: FormEvent, item: OpsCookTimeItem) {
    e.preventDefault();
    const raw = drafts[item.id];
    if (raw === undefined || cookMinutesError(raw) || savingMinutes.has(item.id)) return;
    const minutes = cookMinutesValue(raw);
    setSavingMinutes((prev) => new Set(prev).add(item.id));
    setRowErrors((prev) => withoutKey(prev, item.id));
    setNote(null);
    try {
      const row = await patchOpsCookTime(shopId, item.id, { cook_minutes: minutes });
      putRow(row);
      setDrafts((prev) => withoutKey(prev, item.id));
      setNote(
        minutes === null
          ? `${item.name}: minutes cleared, learns from sales.`
          : `${item.name}: ${minutes} min saved.`,
      );
    } catch (err) {
      setRowErrors((prev) => ({ ...prev, [item.id]: errorText(err, "Could not save the minutes", "cook_minutes") }));
    } finally {
      setSavingMinutes((prev) => {
        const next = new Set(prev);
        next.delete(item.id);
        return next;
      });
    }
  }

  async function downloadSheet() {
    setDownloading(true);
    setDownloadError(null);
    try {
      const got = await downloadOpsCookTimesSheet(shopId);
      saveBlob(got.blob, got.filename || "meelmate-cook-times.xlsx");
    } catch (err) {
      setDownloadError(errorText(err, "Could not download the sheet"));
    } finally {
      setDownloading(false);
    }
  }

  const items = data?.items ?? [];

  return (
    <section className="panel" aria-labelledby="ops-cook-times-head" aria-busy={loading || undefined}>
      <div className="admin-panel-head">
        <h2 id="ops-cook-times-head">Cook times</h2>
        <div className="admin-panel-actions">
          <AdminAction
            type="button"
            className="btn btn-ghost"
            icon="download"
            label={downloading ? "Preparing…" : "Download sheet"}
            showLabel
            disabled={downloading || !data}
            onClick={() => void downloadSheet()}
          />
          <AdminAction
            type="button"
            className="btn btn-secondary"
            icon="upload"
            label="Upload sheet"
            showLabel
            disabled={!data}
            onClick={() => setSheetOpen(true)}
          />
        </div>
        <p className="muted">
          How long each dish normally takes. The kitchen screen and the Service speed report use it. The shop owner
          doesn’t see this.
        </p>
      </div>

      {downloadError ? (
        <div className="error" role="alert">
          {downloadError}
        </div>
      ) : null}

      {loadError ? (
        <div className="error" role="alert">
          {loadError}{" "}
          <button type="button" className="btn btn-ghost" disabled={loading} onClick={() => void load()}>
            Try again
          </button>
        </div>
      ) : null}

      {!data ? (
        loadError ? null : <p className="muted">Loading…</p>
      ) : (
        <>
          {!data.kitchen_screen ? (
            <p className="muted ops-cook-kds-note">Needs the Kitchen screen: nothing is measured until it is on.</p>
          ) : null}
          {items.length === 0 ? (
            <AdminEmptyState
              icon="menu"
              title="No menu items yet"
              description="Cook times show here once the shop adds dishes to its menu."
            />
          ) : (
            <ul className="lines ops-cook-list" aria-label="Menu items">
              {items.map((item) => {
                const saved = cookMinutesInput(item.cook_minutes);
                const draft = drafts[item.id];
                const value = draft ?? saved;
                const minutesError = draft === undefined ? null : cookMinutesError(draft);
                const changed =
                  draft !== undefined && (minutesError !== null || cookMinutesValue(draft) !== (item.cook_minutes ?? null));
                const saving = savingMinutes.has(item.id);
                const learned = learnedLabel(item);
                const shownError = minutesError || rowErrors[item.id] || null;
                const switchId = `ops-cook-${item.id}`;
                const minutesId = `ops-cook-min-${item.id}`;
                const errorId = `ops-cook-err-${item.id}`;
                return (
                  <li key={item.id}>
                    <span className="ops-cook-item">
                      <strong>{item.name}</strong>
                      <span className="muted">
                        {item.category_name}
                        {learned ? ` · ${learned}` : ""}
                      </span>
                    </span>
                    <label
                      className="plan-module-switch admin-availability-switch admin-cook-switch"
                      htmlFor={switchId}
                    >
                      <input
                        id={switchId}
                        type="checkbox"
                        role="switch"
                        checked={item.cooking_time}
                        disabled={switching.has(item.id)}
                        aria-checked={item.cooking_time}
                        aria-label={`${item.name} cooking time`}
                        onChange={(e) => void toggleCooking(item, e.target.checked)}
                      />
                      <span className="plan-module-switch-track" aria-hidden="true">
                        <span className="plan-module-switch-thumb" />
                      </span>
                      <span className="admin-availability-switch-label" aria-hidden="true">
                        {cookTimeLabel(item)}
                      </span>
                    </label>
                    <form className="ops-cook-minutes" onSubmit={(e) => void saveMinutes(e, item)} noValidate>
                      <label htmlFor={minutesId}>Minutes</label>
                      <input
                        id={minutesId}
                        inputMode="numeric"
                        autoComplete="off"
                        value={value}
                        placeholder="Learn"
                        title={`Blank = learn from sales; 1–${COOK_MINUTES_MAX} minutes`}
                        disabled={saving}
                        aria-invalid={minutesError ? true : undefined}
                        aria-describedby={shownError ? errorId : undefined}
                        onChange={(e) => {
                          const next = e.target.value.replace(/[^0-9]/g, "").slice(0, 3);
                          setDrafts((prev) => (next === saved ? withoutKey(prev, item.id) : { ...prev, [item.id]: next }));
                          setRowErrors((prev) => withoutKey(prev, item.id));
                        }}
                      />
                      {changed ? (
                        <button type="submit" className="btn btn-primary" disabled={saving || minutesError !== null}>
                          {saving ? "Saving…" : "Save"}
                        </button>
                      ) : null}
                    </form>
                    {shownError ? (
                      <p id={errorId} className="error ops-cook-row-error" role="alert">
                        {shownError}
                      </p>
                    ) : null}
                  </li>
                );
              })}
            </ul>
          )}
        </>
      )}

      {note ? (
        <p className="muted" role="status" style={{ marginTop: "0.75rem" }}>
          {note}
        </p>
      ) : null}

      <CookTimesSheet
        open={sheetOpen}
        onClose={() => setSheetOpen(false)}
        onSaved={() => void load()}
        download={() => downloadOpsCookTimesSheet(shopId)}
        upload={(file) => uploadOpsCookTimesSheet(shopId, file)}
      />
    </section>
  );
}
