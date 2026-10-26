"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import {
  AttendanceToast,
  type AttendanceToastState,
} from "@/components/admin/attendance/AttendanceToast";
import {
  DeviceFormDrawer,
  type BranchOption,
} from "@/components/admin/attendance/DeviceFormDrawer";
import { DevicesPanel, type DeviceAction } from "@/components/admin/attendance/DevicesPanel";
import { PunchesPanel } from "@/components/admin/attendance/PunchesPanel";
import { RulesPanel, type SaveRulesResult } from "@/components/admin/attendance/RulesPanel";
import { SetupCard } from "@/components/admin/attendance/SetupCard";
import {
  StaffDeviceIdsPanel,
  type SaveDeviceIdResult,
} from "@/components/admin/attendance/StaffDeviceIdsPanel";
import {
  StaffShiftTimesPanel,
  type SaveHoursResult,
} from "@/components/admin/attendance/StaffShiftTimesPanel";
import { api, ApiError } from "@/lib/admin/api";
import { useAdminSession } from "@/lib/admin/useAdminSession";
import {
  commandQueuedMessage,
  consentSentence,
  consentToast,
  deviceName,
  deviceUserHints,
  errorText,
  getRules,
  isConsentRequired,
  isDeviceIdTaken,
  isFeatureDisabled,
  linkedMessage,
  listAttendanceStaff,
  listDevices,
  listDeviceUsers,
  queueDeviceCommand,
  removeDevice,
  saveRules,
  setStaffDeviceId,
  setStaffHours,
  updateDevice,
  type AttendanceDevice,
  type AttendanceSettings,
  type AttendanceStaff,
  type DeviceUser,
  type StaffDeviceIdBody,
} from "@/lib/attendance";
import { useConfirmDialog } from "@/lib/ui/useConfirmDialog";
import { useOnline } from "@/lib/ui/useOnline";
import { usePolling } from "@/lib/ui/usePolling";

import "@/styles/attendance.css";

/**
 * Admin → Attendance → Devices & setup (docs/v2/types/biometric.md § Shop API). Feature
 * `hr.biometric`, owner / manager. Devices, setup steps, staff device IDs (with consent), staff
 * shift times, punches and the shop rules (incl. work hours).
 */

/** Devices report online / last seen; refresh while the page is visible. */
const DEVICE_POLL_MS = 30_000;

type DrawerState = { open: boolean; device: AttendanceDevice | null; key: number };

export function AttendanceSetup() {
  const router = useRouter();
  const session = useAdminSession();
  const signedIn = session.ready && !!session.token;
  const online = useOnline();
  const { confirm, dialog } = useConfirmDialog();

  /** Set when the API says `hr.biometric` is off (403 feature_disabled); holds its Ref. */
  const [featureOff, setFeatureOff] = useState<{ requestId: string | null } | null>(null);
  const [devices, setDevices] = useState<AttendanceDevice[] | null>(null);
  const [devicesError, setDevicesError] = useState<string | null>(null);
  const [usersByDevice, setUsersByDevice] = useState<Record<string, DeviceUser[]>>({});
  const [branches, setBranches] = useState<BranchOption[]>([]);
  const [staff, setStaff] = useState<AttendanceStaff[] | null>(null);
  const [staffError, setStaffError] = useState<string | null>(null);
  const [rules, setRules] = useState<AttendanceSettings | null>(null);
  const [rulesLoadError, setRulesLoadError] = useState<string | null>(null);
  const [busyIds, setBusyIds] = useState<Record<string, boolean>>({});
  const [toast, setToast] = useState<AttendanceToastState | null>(null);
  const toastSeq = useRef(0);
  const [drawer, setDrawer] = useState<DrawerState>({ open: false, device: null, key: 0 });
  /** null until the device list is known; then open by default only when there are none. */
  const [setupOpen, setSetupOpen] = useState<boolean | null>(null);
  const [punchesKey, setPunchesKey] = useState(0);
  const [nowMs, setNowMs] = useState(() => Date.now());

  const canWrite = online;

  const showToast = useCallback((text: string, tone: "ok" | "error" = "ok") => {
    toastSeq.current += 1;
    setToast({ id: toastSeq.current, text, tone });
  }, []);
  const closeToast = useCallback(() => setToast(null), []);

  /** Load failures: feature off → gate screen; expired sign-in → login; else the message. */
  const loadErrorText = useCallback(
    (err: unknown, fallback: string): string => {
      if (isFeatureDisabled(err)) {
        setFeatureOff({ requestId: err instanceof ApiError ? err.requestId : null });
      } else if (err instanceof ApiError && err.status === 401) {
        router.replace("/admin/login");
      }
      return errorText(err, fallback);
    },
    [router],
  );

  const loadDevices = useCallback(async () => {
    try {
      const rows = await listDevices();
      setDevices(rows);
      setDevicesError(null);
      setNowMs(Date.now());
      setSetupOpen((prev) => prev ?? rows.length === 0);
      const pairs = await Promise.all(
        rows.map(async (d) => {
          try {
            return [d.id, await listDeviceUsers(d.id)] as const;
          } catch {
            return [d.id, null] as const;
          }
        }),
      );
      setUsersByDevice((prev) => {
        const next: Record<string, DeviceUser[]> = {};
        for (const [id, users] of pairs) {
          const kept = users ?? prev[id];
          if (kept) next[id] = kept;
        }
        return next;
      });
    } catch (err) {
      setDevicesError(loadErrorText(err, "Could not load the devices"));
    }
  }, [loadErrorText]);

  const loadStaff = useCallback(async () => {
    try {
      setStaff(await listAttendanceStaff());
      setStaffError(null);
    } catch (err) {
      setStaffError(loadErrorText(err, "Could not load the staff list"));
    }
  }, [loadErrorText]);

  const loadRules = useCallback(async () => {
    try {
      setRules(await getRules());
      setRulesLoadError(null);
    } catch (err) {
      setRulesLoadError(loadErrorText(err, "Could not load the rules"));
    }
  }, [loadErrorText]);

  useEffect(() => {
    if (session.ready && !session.token) router.replace("/admin/login");
  }, [router, session.ready, session.token]);

  useEffect(() => {
    if (!signedIn) return;
    void loadStaff();
    void loadRules();
    // Branch picker only; a failure just hides it (single-branch behaviour).
    api<BranchOption[]>("/branches/")
      .then(setBranches)
      .catch(() => setBranches([]));
  }, [signedIn, loadStaff, loadRules]);

  usePolling(loadDevices, { intervalMs: DEVICE_POLL_MS, enabled: signedIn && !featureOff });

  const hints = useMemo(() => deviceUserHints(devices ?? [], usersByDevice), [devices, usersByDevice]);
  const showBranch = branches.length > 1;

  function replaceDevice(saved: AttendanceDevice) {
    setDevices((prev) => {
      if (!prev) return [saved];
      return prev.some((d) => d.id === saved.id)
        ? prev.map((d) => (d.id === saved.id ? saved : d))
        : [...prev, saved];
    });
  }

  async function runDevice(d: AttendanceDevice, work: () => Promise<void>, fallback: string) {
    setBusyIds((b) => ({ ...b, [d.id]: true }));
    try {
      await work();
    } catch (err) {
      if (isFeatureDisabled(err)) loadErrorText(err, fallback);
      showToast(errorText(err, fallback), "error");
    } finally {
      setBusyIds((b) => {
        const next = { ...b };
        delete next[d.id];
        return next;
      });
    }
  }

  async function onDeviceAction(d: AttendanceDevice, action: DeviceAction) {
    const name = deviceName(d);
    if (action.type === "edit") {
      setDrawer((s) => ({ open: true, device: d, key: s.key + 1 }));
      return;
    }
    if (action.type === "remove") {
      const ok = await confirm({
        title: `Remove ${name}?`,
        body: "The device goes back to pending; punches already received stay.",
        confirmLabel: "Remove",
        danger: true,
      });
      if (!ok) return;
      await runDevice(
        d,
        async () => {
          await removeDevice(d.id);
          setDevices((prev) => prev?.filter((x) => x.id !== d.id) ?? prev);
          setPunchesKey((k) => k + 1);
          showToast(`${name} removed. Punches it already sent stay in the list.`);
        },
        "Could not remove the device",
      );
      return;
    }
    if (action.type === "toggle") {
      const disabling = d.status === "active";
      if (disabling) {
        const ok = await confirm({
          title: `Disable ${name}?`,
          body: "While it is disabled, MeelMate turns this device away and its punches don't clock anyone in or out.",
          confirmLabel: "Disable",
          danger: true,
        });
        if (!ok) return;
      }
      await runDevice(
        d,
        async () => {
          const saved = await updateDevice(d.id, { status: disabling ? "disabled" : "active" });
          replaceDevice(saved);
          showToast(disabling ? `${name} disabled.` : `${name} enabled.`);
        },
        disabling ? "Could not disable the device" : "Could not enable the device",
      );
      return;
    }
    if (action.kind === "reboot") {
      const ok = await confirm({
        title: `Restart ${name}?`,
        body: "Staff can't punch for about a minute while it restarts.",
        confirmLabel: "Restart",
      });
      if (!ok) return;
    }
    await runDevice(
      d,
      async () => {
        const queued = await queueDeviceCommand(d.id, action.kind);
        showToast(commandQueuedMessage(action.kind, queued, d));
        await loadDevices();
      },
      "Could not send the command to the device",
    );
  }

  const saveDeviceId = useCallback(
    async (member: AttendanceStaff, body: StaffDeviceIdBody): Promise<SaveDeviceIdResult> => {
      const deviceUserId = body.device_user_id;
      try {
        const res = await setStaffDeviceId(member.id, deviceUserId, body.consent);
        setStaff((prev) => prev?.map((s) => (s.id === member.id ? res.staff : s)) ?? prev);
        const name = res.staff.username || member.username;
        const idChanged = deviceUserId !== member.device_user_id;
        const consentNote = consentToast(name, body);
        const idNote = !idChanged
          ? null
          : deviceUserId
            ? linkedMessage(name, deviceUserId, res.replayed)
            : `Device ID removed for ${member.username}.`;
        showToast([idNote, consentNote].filter(Boolean).join(" ") || `${name} saved.`);
        if (res.replayed > 0) setPunchesKey((k) => k + 1);
        return { ok: true };
      } catch (err) {
        if (isDeviceIdTaken(err)) {
          return { ok: false, error: errorText(err, "That device ID is already used by another staff member.") };
        }
        if (isConsentRequired(err)) {
          return {
            ok: false,
            consentRequired: true,
            error: errorText(err, "Tick that the staff member agreed to use their fingerprint."),
          };
        }
        if (isFeatureDisabled(err)) loadErrorText(err, "");
        return { ok: false, error: errorText(err, "Could not save the device ID") };
      }
    },
    [loadErrorText, showToast],
  );

  const recordConsent = useCallback(
    async (member: AttendanceStaff): Promise<SaveDeviceIdResult | null> => {
      const ok = await confirm({
        title: `Record consent for ${member.username}?`,
        body: consentSentence(member.username),
        confirmLabel: "Record consent",
      });
      if (!ok) return null;
      return saveDeviceId(member, { device_user_id: member.device_user_id, consent: true });
    },
    [confirm, saveDeviceId],
  );

  const linkToStaff = useCallback(
    async (member: AttendanceStaff, deviceUserId: string, consent: boolean): Promise<boolean> => {
      const res = await saveDeviceId(
        member,
        consent ? { device_user_id: deviceUserId, consent: true } : { device_user_id: deviceUserId },
      );
      if (!res.ok) {
        showToast(res.error, "error");
        return false;
      }
      setPunchesKey((k) => k + 1);
      return true;
    },
    [saveDeviceId, showToast],
  );

  async function onSaveRules(patch: Partial<AttendanceSettings>, what: "rules" | "hours"): Promise<SaveRulesResult> {
    try {
      setRules(await saveRules(patch));
      showToast(what === "hours" ? "Work hours saved." : "Rules saved.");
      return { ok: true };
    } catch (err) {
      if (isFeatureDisabled(err)) loadErrorText(err, "");
      return { ok: false, error: errorText(err, "Could not save the rules") };
    }
  }

  const saveHours = useCallback(
    async (
      member: AttendanceStaff,
      hours: { work_start: string | null; work_end: string | null },
    ): Promise<SaveHoursResult> => {
      try {
        const saved = await setStaffHours(member.id, hours);
        setStaff((prev) => prev?.map((s) => (s.id === member.id ? { ...s, ...saved } : s)) ?? prev);
        showToast(
          hours.work_start
            ? `Shift times saved for ${member.username}.`
            : `${member.username} now uses the shop's work hours.`,
        );
        return { ok: true };
      } catch (err) {
        if (isFeatureDisabled(err)) loadErrorText(err, "");
        return { ok: false, error: errorText(err, "Could not save the shift times") };
      }
    },
    [loadErrorText, showToast],
  );

  function onDeviceSaved(saved: AttendanceDevice, mode: "add" | "edit") {
    replaceDevice(saved);
    setDrawer((s) => ({ ...s, open: false }));
    showToast(
      mode === "add"
        ? `${deviceName(saved)} added. Once the device is set up it connects within a minute.`
        : `${deviceName(saved)} saved.`,
    );
    if (mode === "add") void loadDevices();
  }

  if (featureOff) {
    return (
      <div className="att-page">
        <section className="panel">
          <AdminEmptyState
            icon="fingerprint"
            title="Fingerprint attendance is off for this shop"
            description="Ask MeelMate support to switch on Biometric HR for your shop."
          />
          {featureOff.requestId ? (
            <p className="muted" style={{ textAlign: "center" }}>
              Ref: {featureOff.requestId}
            </p>
          ) : null}
        </section>
      </div>
    );
  }

  return (
    <div className="att-page">
      {!online ? (
        <p className="att-offline" role="status">
          You&rsquo;re offline. This page shows what was last loaded; changes can&rsquo;t be saved
          until you&rsquo;re back online.
        </p>
      ) : null}

      <DevicesPanel
        devices={devices}
        error={devicesError}
        showBranch={showBranch}
        canWrite={canWrite}
        busyIds={busyIds}
        nowMs={nowMs}
        onAdd={() => setDrawer((s) => ({ open: true, device: null, key: s.key + 1 }))}
        onRefresh={() => void loadDevices()}
        onAction={(d, action) => void onDeviceAction(d, action)}
      />

      <SetupCard open={setupOpen ?? false} onToggle={setSetupOpen} />

      <StaffDeviceIdsPanel
        staff={staff}
        error={staffError}
        hints={hints}
        canWrite={canWrite}
        onSave={saveDeviceId}
        onRecordConsent={recordConsent}
      />

      <StaffShiftTimesPanel
        staff={staff}
        error={staffError}
        shop={rules}
        canWrite={canWrite}
        onSave={saveHours}
      />

      <PunchesPanel
        enabled={signedIn}
        reloadKey={punchesKey}
        staff={staff}
        hints={hints}
        canWrite={canWrite}
        loadErrorText={loadErrorText}
        onLink={linkToStaff}
      />

      <RulesPanel rules={rules} error={rulesLoadError} canWrite={canWrite} onSave={onSaveRules} />

      <DeviceFormDrawer
        key={drawer.key}
        open={drawer.open}
        device={drawer.device}
        branches={branches}
        canWrite={canWrite}
        onClose={() => setDrawer((s) => ({ ...s, open: false }))}
        onSaved={onDeviceSaved}
      />

      {dialog}
      <AttendanceToast toast={toast} onClose={closeToast} />
    </div>
  );
}
