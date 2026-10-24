"use client";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import {
  agoText,
  deviceInfoParts,
  deviceName,
  deviceStatusLabel,
  type AttendanceDevice,
  type DeviceCommandKind,
} from "@/lib/attendance";
import { formatDateTime } from "@/lib/datetime";

export type DeviceAction =
  | { type: "command"; kind: DeviceCommandKind }
  | { type: "toggle" }
  | { type: "edit" }
  | { type: "remove" };

function seenText(iso: string | null, nowMs: number): string {
  if (!iso) return "Never";
  return agoText(iso, nowMs) ?? formatDateTime(iso);
}

/** Devices section: one card per device with its state and the actions a shop can take. */
export function DevicesPanel({
  devices,
  error,
  showBranch,
  canWrite,
  busyIds,
  nowMs,
  onAdd,
  onRefresh,
  onAction,
}: {
  devices: AttendanceDevice[] | null;
  error: string | null;
  showBranch: boolean;
  canWrite: boolean;
  busyIds: Record<string, boolean>;
  nowMs: number;
  onAdd: () => void;
  onRefresh: () => void;
  onAction: (device: AttendanceDevice, action: DeviceAction) => void;
}) {
  return (
    <section className="panel" aria-labelledby="att-devices-head">
      <div className="admin-panel-head">
        <h2 id="att-devices-head">Devices</h2>
        <div className="att-panel-tools">
          <AdminAction
            className="btn btn-ghost"
            icon="refresh"
            label="Refresh devices"
            onClick={onRefresh}
          />
          {devices && devices.length > 0 ? (
            <AdminAction
              className="btn btn-primary"
              icon="plus"
              label="Add device"
              showLabel
              disabled={!canWrite}
              onClick={onAdd}
            />
          ) : null}
        </div>
        <p className="muted">
          Fingerprint machines that clock staff in and out. A punch starts a shift; the next punch
          ends it.
        </p>
      </div>

      {error ? (
        <div className="error" role="alert">
          {error}
        </div>
      ) : null}

      {!devices ? (
        <p className="muted" role="status">
          {error ? "Could not load the devices." : "Loading devices…"}
        </p>
      ) : devices.length === 0 ? (
        <AdminEmptyState
          icon="fingerprint"
          title="No device yet"
          description="Set the device to talk to MeelMate (steps below), then add its serial number here."
          actionLabel={canWrite ? "Add device" : undefined}
          onAction={onAdd}
        />
      ) : (
        <ul className="att-device-list" aria-label="Attendance devices">
          {devices.map((d) => {
            const name = deviceName(d);
            const busy = Boolean(busyIds[d.id]);
            const active = d.status === "active";
            const info = deviceInfoParts(d.info);
            const connection = d.online ? "Online" : d.last_seen_at ? "Offline" : "Not connected yet";
            return (
              <li key={d.id} className="att-device" data-status={d.status} aria-busy={busy}>
                <div className="att-device-head">
                  <span className="att-dot" data-online={d.online} aria-hidden="true" />
                  <div className="att-device-title">
                    <strong>{name}</strong>
                    {d.label.trim() ? <span className="muted">Serial {d.serial_number}</span> : null}
                  </div>
                  <div className="att-badges">
                    <span className="att-badge" data-tone={d.online ? "ok" : "muted"}>
                      {connection}
                    </span>
                    {!active ? (
                      <span className="att-badge" data-tone="bad">
                        {deviceStatusLabel(d.status)}
                      </span>
                    ) : null}
                  </div>
                </div>

                <dl className="att-meta">
                  {showBranch ? (
                    <div>
                      <dt>Branch</dt>
                      <dd>{d.branch?.name || d.branch?.code || "Shop default branch"}</dd>
                    </div>
                  ) : null}
                  <div>
                    <dt>Last seen</dt>
                    <dd>{seenText(d.last_seen_at, nowMs)}</dd>
                  </div>
                  <div>
                    <dt>Last punch</dt>
                    <dd>{d.last_punch_at ? formatDateTime(d.last_punch_at) : "None yet"}</dd>
                  </div>
                  {d.pending_commands > 0 ? (
                    <div>
                      <dt>Waiting to send</dt>
                      <dd>
                        {d.pending_commands} {d.pending_commands === 1 ? "command" : "commands"}
                      </dd>
                    </div>
                  ) : null}
                </dl>
                {info.length > 0 ? (
                  <p className="muted att-device-info">{info.join(" · ")}</p>
                ) : null}

                <div className="att-actions">
                  <AdminAction
                    className="btn btn-primary"
                    icon="upload"
                    label="Send staff names"
                    showLabel
                    disabled={!canWrite || busy || !active}
                    onClick={() => onAction(d, { type: "command", kind: "push_staff" })}
                  />
                  <AdminAction
                    className="btn btn-ghost"
                    icon="download"
                    label="Read users from device"
                    showLabel
                    disabled={!canWrite || busy || !active}
                    onClick={() => onAction(d, { type: "command", kind: "query_users" })}
                  />
                  <AdminAction
                    className="btn btn-ghost"
                    icon="refresh"
                    label="Restart"
                    showLabel
                    disabled={!canWrite || busy || !active}
                    onClick={() => onAction(d, { type: "command", kind: "reboot" })}
                  />
                  <AdminAction
                    className="btn btn-ghost"
                    icon={active ? "block" : "power"}
                    label={active ? "Disable" : "Enable"}
                    showLabel
                    disabled={!canWrite || busy}
                    onClick={() => onAction(d, { type: "toggle" })}
                  />
                  <AdminAction
                    className="btn btn-ghost"
                    icon="edit"
                    label={`Edit ${name}`}
                    disabled={!canWrite || busy}
                    onClick={() => onAction(d, { type: "edit" })}
                  />
                  <AdminAction
                    className="btn btn-danger"
                    icon="trash"
                    label={`Remove ${name}`}
                    disabled={!canWrite || busy}
                    onClick={() => onAction(d, { type: "remove" })}
                  />
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
