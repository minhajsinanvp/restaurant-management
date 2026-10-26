"use client";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { AdminIcon } from "@/components/admin/AdminIcon";
import { opsTime, profileDeleteBlock, type OpsProfile } from "@/lib/opsBiometric";

/**
 * Superadmin → Biometric → Profiles: the protocol settings per device model. New devices get
 * the default profile; a device can override any setting.
 */
export function OpsProfilesPanel({
  profiles,
  error,
  canWrite,
  busyId,
  onRefresh,
  onCreate,
  onEdit,
  onDelete,
}: {
  profiles: OpsProfile[] | null;
  error: string | null;
  canWrite: boolean;
  busyId: string | null;
  onRefresh: () => void;
  onCreate: () => void;
  onEdit: (p: OpsProfile) => void;
  onDelete: (p: OpsProfile) => void;
}) {
  return (
    <section className="panel" aria-labelledby="ops-bio-profiles-head">
      <div className="admin-panel-head">
        <h2 id="ops-bio-profiles-head">Device profiles</h2>
        <div className="att-panel-tools">
          <AdminAction className="btn btn-ghost" icon="refresh" label="Refresh profiles" onClick={onRefresh} />
          <AdminAction
            className="btn btn-primary"
            icon="plus"
            label="New profile"
            showLabel
            disabled={!canWrite}
            onClick={onCreate}
          />
        </div>
        <p className="muted">
          A profile holds the protocol settings for one device model: handshake lines, command
          texts and timings. New devices get the default profile. Fix a firmware quirk here
          instead of waiting for an app update.
        </p>
      </div>

      {error ? (
        <div className="error" role="alert">
          {error}
        </div>
      ) : null}

      {!profiles ? (
        <p className="muted" role="status">
          {error ? "Could not load the profiles." : "Loading profiles…"}
        </p>
      ) : profiles.length === 0 ? (
        <AdminEmptyState
          icon="settings"
          title="No profiles yet"
          description="Create one for the device model you use (eSSL / ZKTeco push)."
          actionLabel={canWrite ? "New profile" : undefined}
          onAction={onCreate}
        />
      ) : (
        <ul className="att-device-list" aria-label="Device profiles">
          {profiles.map((p) => {
            const block = profileDeleteBlock(p);
            const busy = busyId === p.id;
            const hintId = `ops-bio-profile-${p.id}-block`;
            return (
              <li key={p.id} className="att-device" aria-busy={busy}>
                <div className="att-device-head">
                  <div className="att-device-title">
                    <strong>{p.name || p.code}</strong>
                    <span className="muted">Code {p.code}</span>
                  </div>
                  <div className="att-badges">
                    {p.is_default ? (
                      <span className="att-badge" data-tone="ok">
                        Default for new devices
                      </span>
                    ) : null}
                  </div>
                </div>
                <dl className="att-meta">
                  <div>
                    <dt>Device type</dt>
                    <dd>{p.driver_label || p.driver}</dd>
                  </div>
                  <div>
                    <dt>Devices using it</dt>
                    <dd>{p.device_count}</dd>
                  </div>
                  <div>
                    <dt>Own settings</dt>
                    <dd>
                      {Object.keys(p.settings ?? {}).length === 0
                        ? "None (driver defaults)"
                        : `${Object.keys(p.settings).length} changed`}
                    </dd>
                  </div>
                  <div>
                    <dt>Updated</dt>
                    <dd>{opsTime(p.updated_at)}</dd>
                  </div>
                </dl>
                {p.notes.trim() ? <p className="muted ops-bio-profile-notes">{p.notes}</p> : null}
                <div className="att-actions" style={{ marginTop: ".9rem" }}>
                  <button
                    type="button"
                    className="btn btn-ghost admin-action admin-action-labeled"
                    aria-label={`Edit profile ${p.name || p.code}`}
                    disabled={busy}
                    onClick={() => onEdit(p)}
                  >
                    <AdminIcon name="edit" />
                    <span>Edit</span>
                  </button>
                  <button
                    type="button"
                    className="btn btn-danger admin-action admin-action-labeled"
                    aria-label={`Delete profile ${p.name || p.code}`}
                    aria-describedby={block ? hintId : undefined}
                    disabled={!canWrite || busy || block !== null}
                    onClick={() => onDelete(p)}
                  >
                    <AdminIcon name="trash" />
                    <span>{busy ? "Deleting…" : "Delete"}</span>
                  </button>
                </div>
                {block ? (
                  <p id={hintId} className="att-hint" style={{ marginTop: ".4rem" }}>
                    Can&rsquo;t delete: {block}
                  </p>
                ) : null}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
