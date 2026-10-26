"use client";

import { FormEvent, useState } from "react";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminDrawer } from "@/components/admin/AdminDrawer";
import {
  detailMessages,
  messagesFor,
  otherMessages,
  parseSettingsJson,
  prettyJson,
  sameJson,
  type FieldMessages,
} from "@/lib/jsonSettings";
import {
  createOpsProfile,
  defaultsForDriver,
  isEmptyPatch,
  isValidationError,
  normalizeProfileCode,
  OPS_DRIVERS,
  opsErrorText,
  profileCodeError,
  updateOpsProfile,
  type OpsProfile,
  type OpsProfilePatch,
} from "@/lib/opsBiometric";

import { JsonSettingsField, ReadOnlyJson } from "./JsonSettingsField";

const PROFILE_FIELDS = ["code", "name", "driver", "notes", "is_default", "settings"] as const;

/**
 * Create or edit a device profile. Code and driver are fixed once created. The settings JSON
 * sits above the driver defaults ("anything you leave out uses these"). Remounted per open.
 */
export function OpsProfileDrawer({
  open,
  profile,
  profiles,
  canWrite,
  onClose,
  onSaved,
  onToast,
}: {
  open: boolean;
  /** null = new profile. */
  profile: OpsProfile | null;
  /** All profiles: a new profile borrows its driver's defaults from them. */
  profiles: OpsProfile[];
  canWrite: boolean;
  onClose: () => void;
  onSaved: (profile: OpsProfile, mode: "create" | "edit") => void;
  onToast: (text: string, tone?: "ok" | "error") => void;
}) {
  const editing = profile !== null;
  const [code, setCode] = useState("");
  const [name, setName] = useState(profile?.name ?? "");
  const [driver, setDriver] = useState(profile?.driver ?? OPS_DRIVERS[0].code);
  const [notes, setNotes] = useState(profile?.notes ?? "");
  const [isDefault, setIsDefault] = useState(profile?.is_default ?? false);
  const [settingsText, setSettingsText] = useState(prettyJson(profile?.settings ?? {}));
  const [codeProblem, setCodeProblem] = useState<string | null>(null);
  const [nameProblem, setNameProblem] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldMessages[]>([]);
  const [formError, setFormError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const defaults = profile?.defaults ?? defaultsForDriver(profiles, driver);
  const allowedKeys = defaults ? Object.keys(defaults) : undefined;
  const driverLabel = profile?.driver_label || OPS_DRIVERS.find((d) => d.code === driver)?.label || driver;
  const otherDefault = profiles.find((p) => p.is_default && p.driver === driver && p.id !== profile?.id);
  /** The API refuses to untick the default (another profile must become the default). */
  const lockedDefault = editing && profile.is_default;

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setFormError(null);
    setFieldErrors([]);
    const codeErr = editing ? null : profileCodeError(code);
    const nameErr = name.trim() ? null : "Enter a name.";
    setCodeProblem(codeErr);
    setNameProblem(nameErr);
    const parsed = parseSettingsJson(settingsText, allowedKeys);
    if (codeErr || nameErr || !parsed.ok) {
      setFormError(!parsed.ok && !codeErr && !nameErr ? "Fix the settings first (see below)." : "Check the fields marked below.");
      return;
    }
    setBusy(true);
    try {
      if (!editing) {
        const saved = await createOpsProfile({
          code: normalizeProfileCode(code),
          name: name.trim(),
          driver,
          settings: parsed.value,
          notes: notes.trim(),
          is_default: isDefault,
        });
        onSaved(saved, "create");
        return;
      }
      const patch: OpsProfilePatch = {};
      if (name.trim() !== profile.name) patch.name = name.trim();
      if (notes.trim() !== profile.notes) patch.notes = notes.trim();
      if (isDefault !== profile.is_default) patch.is_default = isDefault;
      if (!sameJson(parsed.value, profile.settings ?? {})) patch.settings = parsed.value;
      if (isEmptyPatch(patch)) {
        onToast("Nothing changed.");
        return;
      }
      onSaved(await updateOpsProfile(profile.id, patch), "edit");
    } catch (err) {
      if (isValidationError(err)) setFieldErrors(detailMessages(err.details));
      setFormError(opsErrorText(err, editing ? "Could not save the profile" : "Could not create the profile"));
    } finally {
      setBusy(false);
    }
  }

  const topErrors = otherMessages(fieldErrors, PROFILE_FIELDS);
  const codeErrors = [...(codeProblem ? [codeProblem] : []), ...messagesFor(fieldErrors, "code")];
  const nameErrors = [...(nameProblem ? [nameProblem] : []), ...messagesFor(fieldErrors, "name")];

  return (
    <AdminDrawer
      open={open}
      title={editing ? `Edit ${profile.name || profile.code}` : "New profile"}
      onClose={onClose}
      wide
      panelClassName="ops-bio-panel"
    >
      <form className="ops-bio-drawer" onSubmit={(e) => void onSubmit(e)} noValidate>
        <div className="ops-bio-block">
          {formError || topErrors.length > 0 ? (
            <div className="error" role="alert">
              {formError}
              {topErrors.length > 0 ? (
                <ul className="ops-bio-errors">
                  {topErrors.map((m) => (
                    <li key={m}>{m}</li>
                  ))}
                </ul>
              ) : null}
            </div>
          ) : null}

          {editing ? (
            <p className="muted">
              Code <strong>{profile.code}</strong> · {driverLabel} · {profile.device_count}{" "}
              {profile.device_count === 1 ? "device" : "devices"}
            </p>
          ) : (
            <>
              <div className="field">
                <label htmlFor="ops-bio-pcode">Code</label>
                <input
                  id="ops-bio-pcode"
                  value={code}
                  onChange={(e) => {
                    setCode(e.target.value);
                    setCodeProblem(null);
                  }}
                  placeholder="essl-x2008"
                  autoComplete="off"
                  autoCapitalize="off"
                  spellCheck={false}
                  maxLength={64}
                  required
                  aria-invalid={codeErrors.length > 0 ? true : undefined}
                  aria-describedby="ops-bio-pcode-help"
                />
                <span id="ops-bio-pcode-help" className="muted">
                  Short id, can&rsquo;t change later. Lower-case letters, digits, - and _.
                </span>
                {codeErrors.length > 0 ? (
                  <span className="att-row-error" role="alert">
                    {codeErrors.join(" ")}
                  </span>
                ) : null}
              </div>
              <div className="field">
                <label htmlFor="ops-bio-pdriver">Device type</label>
                <select
                  id="ops-bio-pdriver"
                  value={driver}
                  onChange={(e) => setDriver(e.target.value)}
                  aria-describedby="ops-bio-pdriver-help"
                >
                  {OPS_DRIVERS.map((d) => (
                    <option key={d.code} value={d.code}>
                      {d.label}
                    </option>
                  ))}
                </select>
                <span id="ops-bio-pdriver-help" className="muted">
                  Can&rsquo;t change later.
                </span>
                {messagesFor(fieldErrors, "driver").length > 0 ? (
                  <span className="att-row-error" role="alert">
                    {messagesFor(fieldErrors, "driver").join(" ")}
                  </span>
                ) : null}
              </div>
            </>
          )}

          <div className="field">
            <label htmlFor="ops-bio-pname">Name</label>
            <input
              id="ops-bio-pname"
              value={name}
              onChange={(e) => {
                setName(e.target.value);
                setNameProblem(null);
              }}
              placeholder="eSSL X2008 (firmware 8.0.4)"
              autoComplete="off"
              maxLength={128}
              required
              aria-invalid={nameErrors.length > 0 ? true : undefined}
            />
            {nameErrors.length > 0 ? (
              <span className="att-row-error" role="alert">
                {nameErrors.join(" ")}
              </span>
            ) : null}
          </div>

          <div className="field">
            <label htmlFor="ops-bio-pnotes">Notes (optional)</label>
            <textarea
              id="ops-bio-pnotes"
              className="ops-bio-notes"
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="Which devices / firmware this is for, and why a setting was changed"
              rows={3}
            />
            {messagesFor(fieldErrors, "notes").length > 0 ? (
              <span className="att-row-error" role="alert">
                {messagesFor(fieldErrors, "notes").join(" ")}
              </span>
            ) : null}
          </div>

          <label className="att-check" htmlFor="ops-bio-pdefault">
            <input
              id="ops-bio-pdefault"
              type="checkbox"
              checked={isDefault}
              disabled={lockedDefault}
              aria-describedby={lockedDefault ? "ops-bio-pdefault-help" : undefined}
              onChange={(e) => setIsDefault(e.target.checked)}
            />
            <span>
              Default for new devices
              {isDefault && otherDefault ? (
                <>
                  {" "}
                  <span className="muted">(replaces {otherDefault.name || otherDefault.code})</span>
                </>
              ) : null}
            </span>
          </label>
          {lockedDefault ? (
            <p id="ops-bio-pdefault-help" className="att-hint">
              This is the default. To change it, open another profile and make that one the default.
            </p>
          ) : null}
          {messagesFor(fieldErrors, "is_default").length > 0 ? (
            <p className="att-row-error" role="alert">
              {messagesFor(fieldErrors, "is_default").join(" ")}
            </p>
          ) : null}
        </div>

        <div className="ops-bio-block">
          <JsonSettingsField
            id="ops-bio-psettings"
            label="Settings"
            help="Only what differs from the driver defaults below. null removes a key; {} = defaults only."
            value={settingsText}
            onChange={setSettingsText}
            allowedKeys={allowedKeys}
            serverErrors={messagesFor(fieldErrors, "settings")}
          />
          {defaults ? (
            <ReadOnlyJson
              title={`Driver defaults · ${driverLabel}`}
              note="Anything you leave out uses these."
              value={defaults}
              open
            />
          ) : (
            <p className="muted">The driver defaults show here once a profile of this type exists.</p>
          )}
        </div>

        <div className="att-actions">
          <AdminAction
            type="submit"
            className="btn btn-primary"
            icon={editing ? "save" : "plus"}
            label={busy ? "Saving…" : editing ? "Save profile" : "Create profile"}
            showLabel
            disabled={busy || !canWrite}
          />
          <AdminAction className="btn btn-ghost" icon="close" label="Cancel" showLabel disabled={busy} onClick={onClose} />
        </div>
        {!canWrite ? (
          <p className="muted" role="status">
            You&rsquo;re offline. Connect to save.
          </p>
        ) : null}
      </form>
    </AdminDrawer>
  );
}
