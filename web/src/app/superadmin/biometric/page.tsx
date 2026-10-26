"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { AdminTabs } from "@/components/admin/AdminTabs";
import {
  AttendanceToast,
  type AttendanceToastState,
} from "@/components/admin/attendance/AttendanceToast";
import { OpsDeviceDrawer } from "@/components/admin/opsBiometric/OpsDeviceDrawer";
import { OpsDevicesPanel } from "@/components/admin/opsBiometric/OpsDevicesPanel";
import { OpsProfileDrawer } from "@/components/admin/opsBiometric/OpsProfileDrawer";
import { OpsProfilesPanel } from "@/components/admin/opsBiometric/OpsProfilesPanel";
import type { OpsShop } from "@/lib/admin/opsShops";
import {
  deleteOpsProfile,
  isProfileInUse,
  listOpsDevices,
  listOpsProfiles,
  listOpsShops,
  opsErrorText,
  type OpsDeviceRow,
  type OpsProfile,
  type OpsStatusFilter,
} from "@/lib/opsBiometric";
import { useConfirmDialog } from "@/lib/ui/useConfirmDialog";
import { useOnline } from "@/lib/ui/useOnline";
import { usePolling } from "@/lib/ui/usePolling";

import "@/styles/attendance.css";
import "@/styles/ops-biometric.css";

/**
 * Superadmin → Biometric (docs/v2/types/biometric.md § Ops / superadmin API): every
 * fingerprint device across shops (pending ones first) and the device profiles.
 */

type Tab = "devices" | "profiles";

/** Devices report online / last seen; refresh while the page is visible. */
const DEVICE_POLL_MS = 30_000;
/** Wait for a pause in typing before searching. */
const SEARCH_DEBOUNCE_MS = 350;

type DeviceDrawer = { open: boolean; id: string; key: number };
type ProfileDrawer = { open: boolean; profile: OpsProfile | null; key: number };

export default function SuperadminBiometricPage() {
  const online = useOnline();
  const { confirm, dialog } = useConfirmDialog();
  const [tab, setTab] = useState<Tab>("devices");

  const [devices, setDevices] = useState<OpsDeviceRow[] | null>(null);
  const [devicesError, setDevicesError] = useState<string | null>(null);
  const [devicesLoading, setDevicesLoading] = useState(false);
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState<OpsStatusFilter>("");
  const [nowMs, setNowMs] = useState(() => Date.now());
  const filterRef = useRef({ q: query, status });
  filterRef.current = { q: query, status };
  const generation = useRef(0);

  const [profiles, setProfiles] = useState<OpsProfile[] | null>(null);
  const [profilesError, setProfilesError] = useState<string | null>(null);
  const [profileBusyId, setProfileBusyId] = useState<string | null>(null);

  const [shops, setShops] = useState<OpsShop[] | null>(null);
  const [shopsError, setShopsError] = useState<string | null>(null);

  const [deviceDrawer, setDeviceDrawer] = useState<DeviceDrawer>({ open: false, id: "", key: 0 });
  const [profileDrawer, setProfileDrawer] = useState<ProfileDrawer>({ open: false, profile: null, key: 0 });

  const [toast, setToast] = useState<AttendanceToastState | null>(null);
  const toastSeq = useRef(0);
  const showToast = useCallback((text: string, tone: "ok" | "error" = "ok") => {
    toastSeq.current += 1;
    setToast({ id: toastSeq.current, text, tone });
  }, []);
  const closeToast = useCallback(() => setToast(null), []);

  const canWrite = online;

  const loadDevices = useCallback(async () => {
    generation.current += 1;
    const gen = generation.current;
    setDevicesLoading(true);
    try {
      const rows = await listOpsDevices(filterRef.current);
      if (gen !== generation.current) return;
      setDevices(rows);
      setDevicesError(null);
      setNowMs(Date.now());
    } catch (err) {
      if (gen !== generation.current) return;
      setDevicesError(opsErrorText(err, "Could not load the devices"));
    } finally {
      if (gen === generation.current) setDevicesLoading(false);
    }
  }, []);

  const loadProfiles = useCallback(async () => {
    try {
      setProfiles(await listOpsProfiles());
      setProfilesError(null);
    } catch (err) {
      setProfilesError(opsErrorText(err, "Could not load the profiles"));
    }
  }, []);

  const loadShops = useCallback(async () => {
    try {
      setShops(await listOpsShops());
      setShopsError(null);
    } catch (err) {
      setShopsError(opsErrorText(err, "Could not load the shops"));
    }
  }, []);

  useEffect(() => {
    const t = new URLSearchParams(window.location.search).get("tab");
    if (t === "profiles") setTab("profiles");
    void loadProfiles();
    void loadShops();
  }, [loadProfiles, loadShops]);

  usePolling(loadDevices, { intervalMs: DEVICE_POLL_MS });

  // Search as the operator types (after a short pause); the status filter applies at once.
  const firstFilterRun = useRef(true);
  useEffect(() => {
    if (firstFilterRun.current) {
      firstFilterRun.current = false;
      return;
    }
    const timer = window.setTimeout(() => void loadDevices(), SEARCH_DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [query, loadDevices]);

  function pickStatus(next: OpsStatusFilter) {
    setStatus(next);
    filterRef.current = { q: query, status: next };
    void loadDevices();
  }

  function pickTab(next: Tab) {
    setTab(next);
    const url = new URL(window.location.href);
    if (next === "profiles") url.searchParams.set("tab", "profiles");
    else url.searchParams.delete("tab");
    window.history.replaceState(null, "", `${url.pathname}${url.search}${url.hash}`);
  }

  function openDevice(d: OpsDeviceRow) {
    setDeviceDrawer((s) => ({ open: true, id: d.id, key: s.key + 1 }));
  }

  async function onDeleteProfile(p: OpsProfile) {
    const ok = await confirm({
      title: `Delete profile ${p.name || p.code}?`,
      body: "No device uses it. This can't be undone.",
      confirmLabel: "Delete",
      danger: true,
    });
    if (!ok) return;
    setProfileBusyId(p.id);
    try {
      await deleteOpsProfile(p.id);
      showToast(`Profile ${p.name || p.code} deleted.`);
      await loadProfiles();
    } catch (err) {
      showToast(
        isProfileInUse(err)
          ? opsErrorText(err, "Devices use this profile, or it is the default.")
          : opsErrorText(err, "Could not delete the profile"),
        "error",
      );
      if (isProfileInUse(err)) void loadProfiles();
    } finally {
      setProfileBusyId(null);
    }
  }

  return (
    <div className="att-page ops-bio">
      {!online ? (
        <p className="att-offline" role="status">
          You&rsquo;re offline. This page shows what was last loaded; changes can&rsquo;t be saved
          until you&rsquo;re back online.
        </p>
      ) : null}

      <AdminTabs<Tab>
        label="Biometric sections"
        value={tab}
        onChange={pickTab}
        tabs={[
          { id: "devices", label: "Devices" },
          { id: "profiles", label: "Profiles", count: profiles?.length },
        ]}
      />

      <div role="tabpanel" aria-labelledby={`admin-tab-${tab}`}>
        {tab === "devices" ? (
          <OpsDevicesPanel
            devices={devices}
            error={devicesError}
            loading={devicesLoading}
            query={query}
            status={status}
            nowMs={nowMs}
            onQuery={setQuery}
            onStatus={pickStatus}
            onSearchNow={() => void loadDevices()}
            onRefresh={() => void loadDevices()}
            onOpen={openDevice}
          />
        ) : (
          <OpsProfilesPanel
            profiles={profiles}
            error={profilesError}
            canWrite={canWrite}
            busyId={profileBusyId}
            onRefresh={() => void loadProfiles()}
            onCreate={() => setProfileDrawer((s) => ({ open: true, profile: null, key: s.key + 1 }))}
            onEdit={(p) => setProfileDrawer((s) => ({ open: true, profile: p, key: s.key + 1 }))}
            onDelete={(p) => void onDeleteProfile(p)}
          />
        )}
      </div>

      {deviceDrawer.open ? (
        <OpsDeviceDrawer
          key={deviceDrawer.key}
          deviceId={deviceDrawer.id}
          open={deviceDrawer.open}
          profiles={profiles ?? []}
          shops={shops}
          shopsError={shopsError}
          canWrite={canWrite}
          nowMs={nowMs}
          confirm={confirm}
          onToast={showToast}
          onChanged={() => {
            void loadDevices();
            void loadProfiles();
          }}
          onDeleted={() => {
            setDeviceDrawer((s) => ({ ...s, open: false }));
            void loadDevices();
          }}
          onClose={() => setDeviceDrawer((s) => ({ ...s, open: false }))}
        />
      ) : null}

      {profileDrawer.open ? (
        <OpsProfileDrawer
          key={profileDrawer.key}
          open={profileDrawer.open}
          profile={profileDrawer.profile}
          profiles={profiles ?? []}
          canWrite={canWrite}
          onToast={showToast}
          onClose={() => setProfileDrawer((s) => ({ ...s, open: false }))}
          onSaved={(saved, mode) => {
            setProfileDrawer((s) => ({ ...s, open: false }));
            showToast(mode === "create" ? `Profile ${saved.name || saved.code} created.` : `Profile ${saved.name || saved.code} saved.`);
            void loadProfiles();
          }}
        />
      ) : null}

      {dialog}
      <AttendanceToast toast={toast} onClose={closeToast} />
    </div>
  );
}
