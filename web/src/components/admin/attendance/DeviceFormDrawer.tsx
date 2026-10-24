"use client";

import { FormEvent, useState } from "react";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminDrawer } from "@/components/admin/AdminDrawer";
import {
  addDevice,
  deviceName,
  errorText,
  isSerialTaken,
  normalizeSerial,
  serialError,
  updateDevice,
  type AttendanceDevice,
} from "@/lib/attendance";

export type BranchOption = { id: string; code: string; name: string; is_default?: boolean };

/**
 * Add a device (serial, label, branch) or edit one (label, branch). Branch is hidden when
 * the shop has one branch — the API then uses the shop's default branch.
 */
export function DeviceFormDrawer({
  open,
  device,
  branches,
  canWrite,
  onClose,
  onSaved,
}: {
  open: boolean;
  /** null = add a new device. */
  device: AttendanceDevice | null;
  branches: BranchOption[];
  canWrite: boolean;
  onClose: () => void;
  onSaved: (device: AttendanceDevice, mode: "add" | "edit") => void;
}) {
  // Remounted per open (key in the parent), so initial state comes straight from props.
  const [serial, setSerial] = useState("");
  const [label, setLabel] = useState(device?.label ?? "");
  const [branchId, setBranchId] = useState(device?.branch?.id ?? "");
  const [serialProblem, setSerialProblem] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const editing = device !== null;
  const showBranch = branches.length > 1;

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setFormError(null);
    if (!editing) {
      const problem = serialError(serial);
      setSerialProblem(problem);
      if (problem) return;
    }
    setBusy(true);
    try {
      const saved = editing
        ? await updateDevice(device.id, {
            label: label.trim(),
            ...(showBranch ? { branch_id: branchId || null } : {}),
          })
        : await addDevice({
            serial_number: normalizeSerial(serial),
            label: label.trim(),
            branch_id: showBranch ? branchId || null : null,
          });
      onSaved(saved, editing ? "edit" : "add");
    } catch (err) {
      if (isSerialTaken(err)) setSerialProblem(errorText(err, "This serial number is already added."));
      else setFormError(errorText(err, editing ? "Could not save the device" : "Could not add the device"));
    } finally {
      setBusy(false);
    }
  }

  const title = editing ? `Edit ${deviceName(device)}` : "Add device";

  return (
    <AdminDrawer open={open} title={title} onClose={onClose}>
      <form onSubmit={onSubmit} noValidate>
        {formError ? (
          <div className="error" role="alert">
            {formError}
          </div>
        ) : null}
        {editing ? (
          <p className="muted">Serial number {device.serial_number}</p>
        ) : (
          <div className="field">
            <label htmlFor="att-serial">Serial number</label>
            <input
              id="att-serial"
              value={serial}
              onChange={(e) => {
                setSerial(e.target.value);
                setSerialProblem(null);
              }}
              placeholder="BJ2C184560587"
              autoComplete="off"
              autoCapitalize="characters"
              spellCheck={false}
              maxLength={40}
              required
              aria-invalid={serialProblem ? true : undefined}
              aria-describedby="att-serial-help att-serial-error"
            />
            <span id="att-serial-help" className="muted">
              On the device: Menu → System Info → Device Info → Serial Number
            </span>
            {serialProblem ? (
              <span id="att-serial-error" className="att-row-error" role="alert">
                {serialProblem}
              </span>
            ) : null}
          </div>
        )}
        <div className="field">
          <label htmlFor="att-label">Name (optional)</label>
          <input
            id="att-label"
            value={label}
            onChange={(e) => setLabel(e.target.value)}
            placeholder="Counter device"
            autoComplete="off"
            maxLength={128}
          />
        </div>
        {showBranch ? (
          <div className="field">
            <label htmlFor="att-branch">Branch</label>
            <select id="att-branch" value={branchId} onChange={(e) => setBranchId(e.target.value)}>
              <option value="">Shop default branch</option>
              {branches.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.name || b.code}
                  {b.is_default ? " (default)" : ""}
                </option>
              ))}
            </select>
            <span className="muted">Shifts from this device count for this branch.</span>
          </div>
        ) : null}
        <div className="att-actions">
          <AdminAction
            type="submit"
            className="btn btn-primary"
            icon={editing ? "save" : "plus"}
            label={editing ? "Save" : "Add device"}
            showLabel
            disabled={busy || !canWrite}
          />
          <AdminAction
            className="btn btn-ghost"
            icon="close"
            label="Cancel"
            showLabel
            disabled={busy}
            onClick={onClose}
          />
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
