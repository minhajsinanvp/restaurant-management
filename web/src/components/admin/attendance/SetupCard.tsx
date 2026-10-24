"use client";

import { useState } from "react";

import { AdminIcon } from "@/components/admin/AdminIcon";
import { deviceServerHost } from "@/lib/attendance";

const SERVER_HOST = deviceServerHost();

/**
 * How to point an eSSL / ZKTeco device at MeelMate (biometric.md § Device setup).
 * Same values for every device and every shop; only the server host differs per environment.
 */
export function SetupCard({ open, onToggle }: { open: boolean; onToggle: (open: boolean) => void }) {
  const [copied, setCopied] = useState(false);

  async function copyHost() {
    try {
      await navigator.clipboard.writeText(SERVER_HOST);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  }

  return (
    <details
      className="panel att-setup"
      open={open}
      onToggle={(e) => onToggle(e.currentTarget.open)}
    >
      <summary>
        <h2>How to connect a device</h2>
        <span className="att-chevron" aria-hidden="true">
          <AdminIcon name="arrow" />
        </span>
      </summary>
      <ol className="att-steps">
        <li>
          On the device open <strong>Menu → Comm. → Cloud Server Setting</strong> and set:
          <dl className="att-settings">
            <dt>Server mode</dt>
            <dd>ADMS</dd>
            <dt>Enable Domain Name</dt>
            <dd>ON</dd>
            <dt>Server address</dt>
            <dd>
              <code>{SERVER_HOST}</code>
              <button type="button" className="att-copy" onClick={() => void copyHost()}>
                {copied ? "Copied" : "Copy"}
              </button>
            </dd>
            <dt>Port</dt>
            <dd>80</dd>
            <dt>Proxy</dt>
            <dd>OFF</dd>
          </dl>
        </li>
        <li>
          Find the serial number in <strong>Menu → System Info → Device Info → Serial Number</strong>{" "}
          and add it here with <strong>Add device</strong>.
        </li>
        <li>
          Under <strong>Staff device IDs</strong>, give each staff member their device ID (the
          user number on the device, for example 7).
        </li>
        <li>
          Press <strong>Send staff names</strong> so the names show on the device, then enroll each
          person&rsquo;s fingerprint on the device under that ID.
        </li>
      </ol>
      <p className="muted" style={{ marginTop: "1rem" }}>
        Fingerprints stay on the device. MeelMate only receives the device ID and the time of each
        punch.
      </p>
    </details>
  );
}
