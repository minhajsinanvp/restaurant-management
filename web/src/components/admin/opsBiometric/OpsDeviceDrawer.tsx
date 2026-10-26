"use client";

import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminDrawer } from "@/components/admin/AdminDrawer";
import type { OpsShop } from "@/lib/admin/opsShops";
import { deviceInfoParts } from "@/lib/attendance";
import {
  detailMessages,
  messagesFor,
  otherMessages,
  parseSettingsJson,
  prettyJson,
  type FieldMessages,
} from "@/lib/jsonSettings";
import {
  canDeleteDevice,
  canSendCommands,
  commandLabel,
  commandStatusText,
  commandTone,
  deleteOpsDevice,
  deviceFormFrom,
  deviceSettingsPatch,
  driverOfProfile,
  getDeviceRequestLog,
  getOpsDevice,
  isDeviceInUse,
  isEmptyPatch,
  isReleaseFirst,
  isValidationError,
  listOpsDeviceCommands,
  listOpsShopBranches,
  opsCommandMessage,
  opsErrorText,
  opsSeenText,
  opsTime,
  patchOpsDevice,
  profilesForDriver,
  queueOpsCommand,
  shopText,
  type DeviceRequestLogRow,
  type OpsCommandKind,
  type OpsDeviceCommand,
  type OpsDeviceDetail,
  type OpsDeviceForm,
  type OpsProfile,
} from "@/lib/opsBiometric";
import type { PrinterMapBranch } from "@/lib/printing";
import type { ConfirmOptions } from "@/lib/ui/useConfirmDialog";

import { JsonSettingsField, ReadOnlyJson } from "./JsonSettingsField";
import { RequestLogTable } from "./RequestLogTable";

const SETTINGS_FIELDS = ["label", "profile_code", "status", "branch_id", "overrides"] as const;
const COMMANDS_SHOWN = 10;

const COMMAND_BUTTONS: { kind: OpsCommandKind; label: string; icon: "check" | "eye" | "refresh" | "download" }[] = [
  { kind: "check", label: "Check", icon: "check" },
  { kind: "info", label: "Info", icon: "eye" },
  { kind: "reboot", label: "Restart", icon: "refresh" },
  { kind: "query_users", label: "Read users", icon: "download" },
];

function branchName(b: PrinterMapBranch): string {
  return `${b.name}${b.is_default ? " (default)" : ""}`;
}

/**
 * Superadmin device drawer: add to / release from a shop, branch, profile, label,
 * active/disabled, overrides JSON (with the effective settings), commands, request log, and
 * delete for junk pending serials. Remounted per open (key in the parent).
 */
export function OpsDeviceDrawer({
  deviceId,
  open,
  profiles,
  shops,
  shopsError,
  canWrite,
  nowMs,
  confirm,
  onToast,
  onChanged,
  onDeleted,
  onClose,
}: {
  deviceId: string;
  open: boolean;
  profiles: OpsProfile[];
  /** null while loading (or after a failure: see `shopsError`). */
  shops: OpsShop[] | null;
  shopsError: string | null;
  canWrite: boolean;
  nowMs: number;
  confirm: (opts: ConfirmOptions) => Promise<boolean>;
  onToast: (text: string, tone?: "ok" | "error") => void;
  onChanged: (device: OpsDeviceDetail) => void;
  onDeleted: (id: string) => void;
  onClose: () => void;
}) {
  const [detail, setDetail] = useState<OpsDeviceDetail | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [form, setForm] = useState<OpsDeviceForm | null>(null);
  const [overridesText, setOverridesText] = useState("{}");
  const [fieldErrors, setFieldErrors] = useState<FieldMessages[]>([]);
  const [formError, setFormError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  /** Branches of the device's shop; null = unknown (picker hidden, shop default used). */
  const [branches, setBranches] = useState<PrinterMapBranch[] | null>(null);

  const [assignShopId, setAssignShopId] = useState("");
  const [assignBranchId, setAssignBranchId] = useState("");
  const [assignBranches, setAssignBranches] = useState<PrinterMapBranch[] | null>(null);
  const [assignError, setAssignError] = useState<string | null>(null);
  const [shopBusy, setShopBusy] = useState(false);

  const [commands, setCommands] = useState<OpsDeviceCommand[] | null>(null);
  const [commandsError, setCommandsError] = useState<string | null>(null);
  const [commandBusy, setCommandBusy] = useState(false);
  const [showAllCommands, setShowAllCommands] = useState(false);

  const [log, setLog] = useState<DeviceRequestLogRow[] | null>(null);
  const [logError, setLogError] = useState<string | null>(null);
  const [logLoading, setLogLoading] = useState(false);

  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);

  const applyDetail = useCallback((d: OpsDeviceDetail) => {
    setDetail(d);
    setForm(deviceFormFrom(d));
    setOverridesText(prettyJson(d.overrides));
    setFieldErrors([]);
    setFormError(null);
  }, []);

  const loadDetail = useCallback(async () => {
    try {
      applyDetail(await getOpsDevice(deviceId));
      setLoadError(null);
    } catch (err) {
      setLoadError(opsErrorText(err, "Could not load the device"));
    }
  }, [deviceId, applyDetail]);

  const loadCommands = useCallback(async () => {
    try {
      setCommands(await listOpsDeviceCommands(deviceId));
      setCommandsError(null);
    } catch (err) {
      setCommandsError(opsErrorText(err, "Could not load the commands"));
    }
  }, [deviceId]);

  const loadLog = useCallback(async () => {
    setLogLoading(true);
    try {
      setLog(await getDeviceRequestLog(deviceId));
      setLogError(null);
    } catch (err) {
      setLogError(opsErrorText(err, "Could not load the request log"));
    } finally {
      setLogLoading(false);
    }
  }, [deviceId]);

  useEffect(() => {
    if (!open) return;
    void loadDetail();
    void loadCommands();
    void loadLog();
  }, [open, loadDetail, loadCommands, loadLog]);

  const tenantId = detail?.tenant?.id ?? null;
  useEffect(() => {
    if (!tenantId) {
      setBranches(null);
      return;
    }
    let live = true;
    listOpsShopBranches(tenantId)
      .then((rows) => live && setBranches(rows))
      .catch(() => live && setBranches(null));
    return () => {
      live = false;
    };
  }, [tenantId]);

  useEffect(() => {
    setAssignBranchId("");
    if (!assignShopId) {
      setAssignBranches(null);
      return;
    }
    let live = true;
    listOpsShopBranches(assignShopId)
      .then((rows) => live && setAssignBranches(rows))
      .catch(() => live && setAssignBranches(null));
    return () => {
      live = false;
    };
  }, [assignShopId]);

  const currentDriver = detail ? driverOfProfile(profiles, detail.profile.code) : null;
  const profileChoices = useMemo(() => {
    const same = profilesForDriver(profiles, currentDriver);
    if (detail && !same.some((p) => p.code === detail.profile.code)) {
      // Profiles failed to load (or the list is stale): still show the current one.
      return [{ code: detail.profile.code, name: detail.profile.name }, ...same];
    }
    return same;
  }, [profiles, currentDriver, detail]);
  const chosenProfile = profiles.find((p) => p.code === form?.profileCode);
  const allowedKeys = chosenProfile ? Object.keys(chosenProfile.defaults ?? {}) : undefined;
  const sortedShops = useMemo(
    () => [...(shops ?? [])].sort((a, b) => (a.name || a.slug).localeCompare(b.name || b.slug)),
    [shops],
  );
  const pickedShop = sortedShops.find((s) => s.id === assignShopId) ?? null;

  const title = detail ? `Device ${detail.serial_number}` : "Device";
  const busy = saving || shopBusy || commandBusy || deleteBusy;

  async function saveSettings(e: FormEvent) {
    e.preventDefault();
    if (!detail || !form) return;
    setFormError(null);
    setFieldErrors([]);
    const parsed = parseSettingsJson(overridesText, allowedKeys);
    if (!parsed.ok) {
      setFormError("Fix the overrides first (see below).");
      document.getElementById("ops-bio-overrides")?.focus();
      return;
    }
    const patch = deviceSettingsPatch(
      detail,
      { ...form, overrides: parsed.value },
      { branchKnown: branches !== null && branches.length > 1 },
    );
    if (isEmptyPatch(patch)) {
      onToast("Nothing changed.");
      return;
    }
    setSaving(true);
    try {
      const saved = await patchOpsDevice(detail.id, patch);
      applyDetail(saved);
      onChanged(saved);
      onToast(`${saved.serial_number} saved.`);
    } catch (err) {
      if (isValidationError(err)) setFieldErrors(detailMessages(err.details));
      setFormError(opsErrorText(err, "Could not save the device"));
    } finally {
      setSaving(false);
    }
  }

  async function assignToShop(e: FormEvent) {
    e.preventDefault();
    if (!detail) return;
    if (!pickedShop) {
      setAssignError("Pick a shop.");
      return;
    }
    setAssignError(null);
    setShopBusy(true);
    try {
      const withBranch = assignBranches && assignBranches.length > 1 && assignBranchId;
      const saved = await patchOpsDevice(detail.id, {
        tenant_id: pickedShop.id,
        ...(withBranch ? { branch_id: assignBranchId } : {}),
      });
      applyDetail(saved);
      onChanged(saved);
      setAssignShopId("");
      onToast(
        `${saved.serial_number} added to ${pickedShop.name || pickedShop.slug}. MeelMate asks the device for its user list next time it checks in.`,
      );
    } catch (err) {
      const extra = isValidationError(err)
        ? detailMessages(err.details).flatMap((f) => f.messages.map((m) => (f.field ? `${f.field}: ${m}` : m)))
        : [];
      const base = isReleaseFirst(err)
        ? opsErrorText(err, "This device is in another shop. Release it there first; its punches stay with that shop.")
        : opsErrorText(err, "Could not add the device to the shop");
      setAssignError([base, ...extra].join(" "));
    } finally {
      setShopBusy(false);
    }
  }

  async function releaseFromShop() {
    if (!detail?.tenant) return;
    const shop = shopText(detail.tenant);
    const ok = await confirm({
      title: `Release ${detail.serial_number} from ${shop}?`,
      body: "It goes back to Waiting to be added. Punches it already sent stay with the shop.",
      confirmLabel: "Release",
      danger: true,
    });
    if (!ok) return;
    setShopBusy(true);
    setAssignError(null);
    try {
      const saved = await patchOpsDevice(detail.id, { tenant_id: null });
      applyDetail(saved);
      onChanged(saved);
      onToast(`${saved.serial_number} released from ${shop}. Its punches stay with the shop.`);
    } catch (err) {
      setAssignError(opsErrorText(err, "Could not release the device"));
    } finally {
      setShopBusy(false);
    }
  }

  async function runCommand(kind: OpsCommandKind) {
    if (!detail) return;
    if (kind === "reboot") {
      const ok = await confirm({
        title: `Restart ${detail.serial_number}?`,
        body: "Staff can't punch for about a minute while it restarts.",
        confirmLabel: "Restart",
      });
      if (!ok) return;
    }
    setCommandBusy(true);
    try {
      await queueOpsCommand(detail.id, kind);
      onToast(opsCommandMessage(kind, detail.online));
      await loadCommands();
    } catch (err) {
      onToast(opsErrorText(err, "Could not queue the command"), "error");
    } finally {
      setCommandBusy(false);
    }
  }

  async function deleteDevice() {
    if (!detail) return;
    const ok = await confirm({
      title: `Delete ${detail.serial_number}?`,
      body: "Only for junk or test serials. If this device connects again, it shows up under Waiting to be added again.",
      confirmLabel: "Delete",
      danger: true,
    });
    if (!ok) return;
    setDeleteBusy(true);
    setDeleteError(null);
    try {
      await deleteOpsDevice(detail.id);
      onToast(`${detail.serial_number} deleted.`);
      onDeleted(detail.id);
    } catch (err) {
      setDeleteError(
        isDeviceInUse(err)
          ? opsErrorText(err, "Only a device waiting to be added, with no shop, can be deleted.")
          : opsErrorText(err, "Could not delete the device"),
      );
      if (isDeviceInUse(err)) void loadDetail();
    } finally {
      setDeleteBusy(false);
    }
  }

  const sortedCommands = useMemo(
    () => [...(commands ?? [])].sort((a, b) => b.id - a.id),
    [commands],
  );
  const shownCommands = showAllCommands ? sortedCommands : sortedCommands.slice(0, COMMANDS_SHOWN);
  const topErrors = otherMessages(fieldErrors, SETTINGS_FIELDS);
  const showBranchPicker = Boolean(detail?.tenant && branches && branches.length > 1);

  return (
    <AdminDrawer open={open} title={title} onClose={onClose} wide panelClassName="ops-bio-panel">
      {!detail ? (
        loadError ? (
          <div className="error" role="alert">
            {loadError}
            <div className="att-actions" style={{ marginTop: ".6rem" }}>
              <AdminAction className="btn btn-ghost" icon="refresh" label="Try again" showLabel onClick={() => void loadDetail()} />
            </div>
          </div>
        ) : (
          <p className="muted" role="status">
            Loading the device…
          </p>
        )
      ) : (
        <div className="ops-bio-drawer">
          {/* ----- Summary ----- */}
          <div className="ops-bio-block">
            <div className="att-device-head">
              <span className="att-dot" data-online={detail.online} aria-hidden="true" />
              <div className="att-device-title">
                <strong>{detail.label.trim() || detail.serial_number}</strong>
                <span className="muted">
                  {detail.online ? "Online" : detail.last_seen_at ? "Offline" : "Not connected yet"} · last seen{" "}
                  {opsSeenText(detail.last_seen_at, nowMs).toLowerCase()}
                </span>
              </div>
              <div className="att-badges">
                {detail.tenant && !detail.tenant.feature_on ? (
                  <span className="att-badge" data-tone="bad">
                    Biometric module off
                  </span>
                ) : null}
                <span
                  className="att-badge"
                  data-tone={detail.status === "active" ? "ok" : detail.status === "disabled" ? "bad" : "warn"}
                >
                  {detail.status === "pending" ? "Waiting to be added" : detail.status === "active" ? "Active" : "Disabled"}
                </span>
              </div>
            </div>
            <dl className="att-meta">
              <div>
                <dt>Serial</dt>
                <dd>{detail.serial_number}</dd>
              </div>
              <div>
                <dt>Last IP</dt>
                <dd>{detail.last_ip || "—"}</dd>
              </div>
              <div>
                <dt>Last punch</dt>
                <dd>{detail.last_punch_at ? opsTime(detail.last_punch_at) : "None yet"}</dd>
              </div>
              <div>
                <dt>Punches, 7 days</dt>
                <dd>{detail.punches_7d}</dd>
              </div>
              <div>
                <dt>Users it reported</dt>
                <dd>{detail.device_users}</dd>
              </div>
              <div>
                <dt>First seen</dt>
                <dd>{opsTime(detail.created_at)}</dd>
              </div>
              {detail.claimed_at ? (
                <div>
                  <dt>In this shop since</dt>
                  <dd>{opsTime(detail.claimed_at)}</dd>
                </div>
              ) : null}
            </dl>
            {deviceInfoParts(detail.info).length > 0 ? (
              <p className="muted att-device-info">{deviceInfoParts(detail.info).join(" · ")}</p>
            ) : null}
          </div>

          {/* ----- Shop ----- */}
          <div className="ops-bio-block" aria-labelledby="ops-bio-shop-head" role="group">
            <h3 id="ops-bio-shop-head">Shop</h3>
            {detail.tenant ? (
              <>
                <p className="muted">
                  In <strong>{shopText(detail.tenant)}</strong>. To move it to another shop, release it
                  first, then add it there.
                </p>
                {!detail.tenant.feature_on ? (
                  <p className="att-offline" role="note">
                    The Biometric module is off for this shop, so MeelMate turns the device away. Switch
                    it on in Shops → this shop → Modules.
                  </p>
                ) : null}
                <div className="att-actions">
                  <AdminAction
                    className="btn btn-danger"
                    icon="unlock"
                    label={shopBusy ? "Releasing…" : "Release from shop"}
                    showLabel
                    disabled={!canWrite || busy}
                    onClick={() => void releaseFromShop()}
                  />
                </div>
              </>
            ) : (
              <form onSubmit={(e) => void assignToShop(e)} noValidate>
                <p className="muted">
                  Waiting to be added. Pick the shop it belongs to; punches count from now on.
                </p>
                <div className="field">
                  <label htmlFor="ops-bio-assign-shop">Shop</label>
                  <select
                    id="ops-bio-assign-shop"
                    value={assignShopId}
                    onChange={(e) => {
                      setAssignShopId(e.target.value);
                      setAssignError(null);
                    }}
                    disabled={!shops}
                  >
                    <option value="">{shops ? "Choose a shop…" : shopsError ? "Could not load shops" : "Loading shops…"}</option>
                    {sortedShops.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.name && s.name !== s.slug ? `${s.name} (${s.slug})` : s.slug}
                      </option>
                    ))}
                  </select>
                  {shopsError ? <span className="att-row-error">{shopsError}</span> : null}
                </div>
                {pickedShop && !(pickedShop.features ?? []).includes("hr.biometric") ? (
                  <p className="att-offline" role="note">
                    The Biometric module is off for {pickedShop.name || pickedShop.slug}. You can still add
                    the device, but it is turned away until the module is switched on.
                  </p>
                ) : null}
                {assignBranches && assignBranches.length > 1 ? (
                  <div className="field">
                    <label htmlFor="ops-bio-assign-branch">Branch</label>
                    <select
                      id="ops-bio-assign-branch"
                      value={assignBranchId}
                      onChange={(e) => setAssignBranchId(e.target.value)}
                    >
                      <option value="">Shop default branch</option>
                      {assignBranches.map((b) => (
                        <option key={b.id} value={b.id}>
                          {branchName(b)}
                        </option>
                      ))}
                    </select>
                  </div>
                ) : null}
                {assignError ? (
                  <div className="error" role="alert">
                    {assignError}
                  </div>
                ) : null}
                <div className="att-actions">
                  <AdminAction
                    type="submit"
                    className="btn btn-primary"
                    icon="plus"
                    label={shopBusy ? "Adding…" : "Add to shop"}
                    showLabel
                    disabled={!canWrite || busy || !assignShopId}
                  />
                </div>
              </form>
            )}
            {detail.tenant && assignError ? (
              <div className="error" role="alert">
                {assignError}
              </div>
            ) : null}
          </div>

          {/* ----- Settings ----- */}
          {form ? (
            <form className="ops-bio-block" onSubmit={(e) => void saveSettings(e)} noValidate aria-labelledby="ops-bio-settings-head">
              <h3 id="ops-bio-settings-head">Device settings</h3>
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
              <div className="field">
                <label htmlFor="ops-bio-label">Name (optional)</label>
                <input
                  id="ops-bio-label"
                  value={form.label}
                  onChange={(e) => setForm({ ...form, label: e.target.value })}
                  maxLength={128}
                  autoComplete="off"
                  placeholder="Counter device"
                />
                <FieldErrors messages={messagesFor(fieldErrors, "label")} />
              </div>
              <div className="field">
                <label htmlFor="ops-bio-profile">Profile</label>
                <select
                  id="ops-bio-profile"
                  value={form.profileCode}
                  onChange={(e) => setForm({ ...form, profileCode: e.target.value })}
                  aria-describedby="ops-bio-profile-help"
                >
                  {profileChoices.map((p) => (
                    <option key={p.code} value={p.code}>
                      {p.name || p.code}
                    </option>
                  ))}
                </select>
                <span id="ops-bio-profile-help" className="muted">
                  Protocol settings shared by devices of the same model. Edit them on the Profiles tab.
                </span>
                <FieldErrors messages={messagesFor(fieldErrors, "profile_code")} />
              </div>
              {detail.tenant ? (
                <fieldset className="ops-bio-radios">
                  <legend>Status</legend>
                  <label>
                    <input
                      type="radio"
                      name="ops-bio-status"
                      value="active"
                      checked={form.status === "active"}
                      onChange={() => setForm({ ...form, status: "active" })}
                    />
                    Active
                  </label>
                  <label>
                    <input
                      type="radio"
                      name="ops-bio-status"
                      value="disabled"
                      checked={form.status === "disabled"}
                      onChange={() => setForm({ ...form, status: "disabled" })}
                    />
                    Disabled
                  </label>
                  <FieldErrors messages={messagesFor(fieldErrors, "status")} />
                </fieldset>
              ) : null}
              {showBranchPicker && branches ? (
                <div className="field">
                  <label htmlFor="ops-bio-branch">Branch</label>
                  <select
                    id="ops-bio-branch"
                    value={form.branchId}
                    onChange={(e) => setForm({ ...form, branchId: e.target.value })}
                  >
                    <option value="">Shop default branch</option>
                    {branches.map((b) => (
                      <option key={b.id} value={b.id}>
                        {branchName(b)}
                      </option>
                    ))}
                  </select>
                  <FieldErrors messages={messagesFor(fieldErrors, "branch_id")} />
                </div>
              ) : null}
              <JsonSettingsField
                id="ops-bio-overrides"
                label="Overrides for this device"
                help='Only what should differ from the profile, e.g. {"options": {"Delay": "10"}}. null removes a key; {} = use the profile as is.'
                value={overridesText}
                onChange={setOverridesText}
                allowedKeys={allowedKeys}
                serverErrors={messagesFor(fieldErrors, "overrides")}
              />
              <ReadOnlyJson
                title="Effective settings (what this device gets)"
                note="Driver defaults, then the profile, then these overrides. Shows the saved values."
                value={detail.effective_settings}
              />
              <div className="att-actions" style={{ marginTop: "1rem" }}>
                <AdminAction
                  type="submit"
                  className="btn btn-primary"
                  icon="save"
                  label={saving ? "Saving…" : "Save settings"}
                  showLabel
                  disabled={!canWrite || busy}
                />
              </div>
            </form>
          ) : null}

          {/* ----- Commands ----- */}
          <div className="ops-bio-block" aria-labelledby="ops-bio-commands-head" role="group">
            <h3 id="ops-bio-commands-head">Commands</h3>
            <p className="muted">
              {canSendCommands(detail)
                ? "Sent on the device's next check-in."
                : "Commands can be sent once the device is in a shop and active."}
            </p>
            <div className="att-actions">
              {COMMAND_BUTTONS.map((c) => (
                <AdminAction
                  key={c.kind}
                  className="btn btn-ghost"
                  icon={c.icon}
                  label={c.label}
                  showLabel
                  disabled={!canWrite || busy || !canSendCommands(detail)}
                  onClick={() => void runCommand(c.kind)}
                />
              ))}
            </div>
            {commandsError ? (
              <div className="error" role="alert">
                {commandsError}
              </div>
            ) : null}
            {commands && commands.length === 0 ? <p className="muted">No commands sent yet.</p> : null}
            {shownCommands.length > 0 ? (
              <ul className="ops-bio-commands" aria-label="Last commands">
                {shownCommands.map((c) => (
                  <li key={c.id}>
                    <span>
                      <strong>{commandLabel(c.kind)}</strong>{" "}
                      <span className="muted">
                        · {opsTime(c.created_at)}
                        {c.done_at ? ` · answered ${opsTime(c.done_at)}` : ""}
                      </span>
                    </span>
                    <span className="att-badge" data-tone={commandTone(c.status)}>
                      {commandStatusText(c)}
                    </span>
                  </li>
                ))}
              </ul>
            ) : null}
            {sortedCommands.length > COMMANDS_SHOWN ? (
              <button
                type="button"
                className="ops-bio-toggle"
                aria-expanded={showAllCommands}
                onClick={() => setShowAllCommands((v) => !v)}
              >
                {showAllCommands ? "Show fewer" : `Show all ${sortedCommands.length}`}
              </button>
            ) : null}
          </div>

          {/* ----- Request log ----- */}
          <RequestLogTable rows={log} error={logError} loading={logLoading} onRefresh={() => void loadLog()} />

          {/* ----- Delete (junk pending serials only) ----- */}
          {canDeleteDevice(detail) ? (
            <div className="ops-bio-block" aria-labelledby="ops-bio-delete-head" role="group">
              <h3 id="ops-bio-delete-head">Delete</h3>
              <p className="muted">For junk or test serials that should not be here.</p>
              {deleteError ? (
                <div className="error" role="alert">
                  {deleteError}
                </div>
              ) : null}
              <AdminAction
                className="btn btn-danger"
                icon="trash"
                label={deleteBusy ? "Deleting…" : "Delete device"}
                showLabel
                disabled={!canWrite || busy}
                onClick={() => void deleteDevice()}
              />
            </div>
          ) : null}

          {!canWrite ? (
            <p className="muted" role="status">
              You&rsquo;re offline. Connect to make changes.
            </p>
          ) : null}
        </div>
      )}
    </AdminDrawer>
  );
}

function FieldErrors({ messages }: { messages: string[] }) {
  if (messages.length === 0) return null;
  return (
    <span className="att-row-error" role="alert">
      {messages.join(" ")}
    </span>
  );
}
