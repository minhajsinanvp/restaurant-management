"use client";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { AdminIcon } from "@/components/admin/AdminIcon";
import { deviceInfoParts } from "@/lib/attendance";
import {
  groupOpsDevices,
  opsSeenText,
  opsTime,
  shopText,
  type OpsDeviceRow,
  type OpsStatusFilter,
} from "@/lib/opsBiometric";

const STATUS_OPTIONS: { value: OpsStatusFilter; label: string }[] = [
  { value: "", label: "All devices" },
  { value: "pending", label: "Waiting to be added" },
  { value: "active", label: "In shops" },
  { value: "disabled", label: "Disabled" },
];

/**
 * Superadmin → Biometric → Devices: search + status filter, then "Waiting to be added"
 * (first), "In shops" and "Disabled" sections of device cards.
 */
export function OpsDevicesPanel({
  devices,
  error,
  loading,
  query,
  status,
  nowMs,
  onQuery,
  onStatus,
  onSearchNow,
  onRefresh,
  onOpen,
}: {
  devices: OpsDeviceRow[] | null;
  error: string | null;
  loading: boolean;
  query: string;
  status: OpsStatusFilter;
  nowMs: number;
  onQuery: (q: string) => void;
  onStatus: (s: OpsStatusFilter) => void;
  onSearchNow: () => void;
  onRefresh: () => void;
  onOpen: (d: OpsDeviceRow) => void;
}) {
  const groups = groupOpsDevices(devices ?? []);
  const filtered = Boolean(query.trim() || status);
  const show = (s: OpsStatusFilter) => !status || status === s;

  return (
    <section className="panel" aria-labelledby="ops-bio-devices-head">
      <div className="admin-panel-head">
        <h2 id="ops-bio-devices-head">Devices</h2>
        <AdminAction
          className="btn btn-ghost"
          icon="refresh"
          label={loading ? "Loading…" : "Refresh devices"}
          disabled={loading}
          onClick={onRefresh}
        />
        <p className="muted">
          Every fingerprint device that has talked to MeelMate. Open one to add it to a shop,
          change its profile or settings, send commands, or read what it sent.
        </p>
      </div>

      <form
        className="ops-bio-filters"
        role="search"
        onSubmit={(e) => {
          e.preventDefault();
          onSearchNow();
        }}
      >
        <div className="field">
          <label htmlFor="ops-bio-q">Search</label>
          <input
            id="ops-bio-q"
            type="search"
            value={query}
            onChange={(e) => onQuery(e.target.value)}
            placeholder="Serial number, name or shop code"
            autoComplete="off"
            spellCheck={false}
            maxLength={64}
          />
        </div>
        <div className="field">
          <label htmlFor="ops-bio-status">Show</label>
          <select
            id="ops-bio-status"
            value={status}
            onChange={(e) => onStatus(e.target.value as OpsStatusFilter)}
          >
            {STATUS_OPTIONS.map((o) => (
              <option key={o.value || "all"} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        </div>
      </form>

      {error ? (
        <div className="error" role="alert">
          {error}
        </div>
      ) : null}

      {!devices ? (
        <p className="muted" role="status">
          {error ? "Could not load the devices." : "Loading devices…"}
        </p>
      ) : devices.length === 0 && filtered ? (
        <AdminEmptyState
          icon="fingerprint"
          title="No devices match"
          description="Try another serial number or shop code, or show all devices."
        />
      ) : devices.length === 0 ? (
        <AdminEmptyState
          icon="fingerprint"
          title="No devices yet"
          description="A device shows up here the first time it connects to MeelMate. Set its server address to MeelMate (see Admin → Attendance devices → setup steps)."
        />
      ) : (
        <>
          {show("pending") ? (
            <DeviceSection
              id="ops-bio-pending"
              className="ops-bio-pending"
              title="Waiting to be added"
              note="A device appears here when it first connects with a serial number no shop has added yet. It keeps its punches until it is added. Add it to a shop, or delete junk and test serials."
              empty="No device is waiting."
              rows={groups.pending}
              nowMs={nowMs}
              onOpen={onOpen}
            />
          ) : null}
          {show("active") && (groups.active.length > 0 || status === "active") ? (
            <DeviceSection
              id="ops-bio-active"
              title="In shops"
              rows={groups.active}
              empty="No active devices."
              nowMs={nowMs}
              onOpen={onOpen}
            />
          ) : null}
          {show("disabled") && (groups.disabled.length > 0 || status === "disabled") ? (
            <DeviceSection
              id="ops-bio-disabled"
              title="Disabled"
              note="MeelMate turns these devices away; their punches don't clock anyone in or out."
              rows={groups.disabled}
              empty="No disabled devices."
              nowMs={nowMs}
              onOpen={onOpen}
            />
          ) : null}
        </>
      )}
    </section>
  );
}

function DeviceSection({
  id,
  className,
  title,
  note,
  empty,
  rows,
  nowMs,
  onOpen,
}: {
  id: string;
  className?: string;
  title: string;
  note?: string;
  empty: string;
  rows: OpsDeviceRow[];
  nowMs: number;
  onOpen: (d: OpsDeviceRow) => void;
}) {
  return (
    <div className={`ops-bio-section${className ? ` ${className}` : ""}`} aria-labelledby={`${id}-head`} role="group">
      <h3 id={`${id}-head`}>
        {title} <span className="ops-bio-count">{rows.length}</span>
      </h3>
      {note ? <p className="muted">{note}</p> : null}
      {rows.length === 0 ? (
        <p className="muted">{empty}</p>
      ) : (
        <ul className="att-device-list" aria-label={title}>
          {rows.map((d) => (
            <DeviceCard key={d.id} device={d} nowMs={nowMs} onOpen={() => onOpen(d)} />
          ))}
        </ul>
      )}
    </div>
  );
}

function DeviceCard({ device: d, nowMs, onOpen }: { device: OpsDeviceRow; nowMs: number; onOpen: () => void }) {
  const info = deviceInfoParts(d.info);
  const connection = d.online ? "Online" : d.last_seen_at ? "Offline" : "Not connected yet";
  return (
    <li className="att-device" data-status={d.status}>
      <div className="att-device-head">
        <span className="att-dot" data-online={d.online} aria-hidden="true" />
        <div className="att-device-title">
          <strong>{d.serial_number}</strong>
          {d.label.trim() ? <span className="muted">{d.label}</span> : null}
        </div>
        <div className="att-badges">
          <span className="att-badge" data-tone={d.online ? "ok" : "muted"}>
            {connection}
          </span>
          {d.tenant && !d.tenant.feature_on ? (
            <span className="att-badge" data-tone="bad">
              Biometric module off
            </span>
          ) : null}
          {d.status === "disabled" ? (
            <span className="att-badge" data-tone="bad">
              Disabled
            </span>
          ) : null}
        </div>
      </div>

      <dl className="att-meta">
        <div>
          <dt>Shop</dt>
          <dd>{d.tenant ? shopText(d.tenant) : "Not added yet"}</dd>
        </div>
        {d.tenant ? (
          <div>
            <dt>Branch</dt>
            <dd>{d.branch?.name || d.branch?.code || "Shop default branch"}</dd>
          </div>
        ) : null}
        <div>
          <dt>Profile</dt>
          <dd>{d.profile.name || d.profile.code}</dd>
        </div>
        <div>
          <dt>Last seen</dt>
          <dd>{opsSeenText(d.last_seen_at, nowMs)}</dd>
        </div>
        <div>
          <dt>Last IP</dt>
          <dd>{d.last_ip || "—"}</dd>
        </div>
        <div>
          <dt>Last punch</dt>
          <dd>{d.last_punch_at ? opsTime(d.last_punch_at) : "None yet"}</dd>
        </div>
        <div>
          <dt>Punches, 7 days</dt>
          <dd>{d.punches_7d}</dd>
        </div>
      </dl>
      {info.length > 0 ? <p className="muted att-device-info">{info.join(" · ")}</p> : null}

      <div className="att-actions">
        <button
          type="button"
          className={`btn ${d.tenant ? "btn-ghost" : "btn-primary"} admin-action admin-action-labeled`}
          aria-label={d.tenant ? `Manage device ${d.serial_number}` : `Add device ${d.serial_number} to a shop`}
          onClick={onOpen}
        >
          <AdminIcon name={d.tenant ? "settings" : "plus"} />
          <span>{d.tenant ? "Manage" : "Add to a shop"}</span>
        </button>
      </div>
    </li>
  );
}
