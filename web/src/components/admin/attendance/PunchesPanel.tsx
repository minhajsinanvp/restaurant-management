"use client";

import { FormEvent, useCallback, useEffect, useRef, useState } from "react";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { AdminTabs } from "@/components/admin/AdminTabs";
import {
  consentSentence,
  groupUnlinked,
  hintsForId,
  listPunches,
  PUNCH_PAGE_SIZE,
  punchStatusLabel,
  punchTone,
  suggestStaffForId,
  type AttendancePunch,
  type AttendanceStaff,
  type DeviceUserHint,
  type PageInfo,
} from "@/lib/attendance";
import { formatDateTime } from "@/lib/datetime";

type Tab = "unlinked" | "all";

type ListState = {
  rows: AttendancePunch[] | null;
  page: PageInfo | null;
  error: string | null;
  loadingMore: boolean;
};

const EMPTY_LIST: ListState = { rows: null, page: null, error: null, loadingMore: false };

/** "Needs linking" pulls the server's max page so grouping by device ID sees most of them. */
const UNLINKED_PAGE_SIZE = 200;

const PUNCH_TIME: Intl.DateTimeFormatOptions = { second: "2-digit" };

function mergeRows(prev: AttendancePunch[] | null, next: AttendancePunch[]): AttendancePunch[] {
  if (!prev) return next;
  const seen = new Set(prev.map((r) => r.id));
  return [...prev, ...next.filter((r) => !seen.has(r.id))];
}

/**
 * Punches: "Needs linking" (device IDs no staff member has yet, grouped by ID with a Link
 * action) and "All recent" (newest first, Load more).
 */
export function PunchesPanel({
  enabled,
  reloadKey,
  staff,
  hints,
  canWrite,
  loadErrorText,
  onLink,
}: {
  enabled: boolean;
  /** Bump to reload both lists from the top (after linking, refresh). */
  reloadKey: number;
  staff: AttendanceStaff[] | null;
  hints: DeviceUserHint[];
  canWrite: boolean;
  /** Turns a load failure into text (and handles sign-out / feature off in the parent). */
  loadErrorText: (err: unknown, fallback: string) => string;
  /** `consent: true` when the owner ticked that the staff member agreed (§ Staff consent). */
  onLink: (member: AttendanceStaff, deviceUserId: string, consent: boolean) => Promise<boolean>;
}) {
  const [tab, setTab] = useState<Tab>("unlinked");
  const [lists, setLists] = useState<Record<Tab, ListState>>({
    unlinked: EMPTY_LIST,
    all: EMPTY_LIST,
  });
  const [linking, setLinking] = useState<string | null>(null);
  const [linkUserId, setLinkUserId] = useState("");
  const [linkBusy, setLinkBusy] = useState(false);
  const [linkConsent, setLinkConsent] = useState(false);
  const [linkError, setLinkError] = useState<string | null>(null);
  const userPickedTab = useRef(false);

  const loadList = useCallback(
    async (which: Tab, offset: number) => {
      if (offset > 0) {
        setLists((prev) => ({ ...prev, [which]: { ...prev[which], loadingMore: true } }));
      }
      try {
        const res = await listPunches({
          status: which === "unlinked" ? "unlinked" : undefined,
          offset,
          limit: which === "unlinked" ? UNLINKED_PAGE_SIZE : PUNCH_PAGE_SIZE,
        });
        setLists((prev) => ({
          ...prev,
          [which]: {
            rows: offset === 0 ? res.rows : mergeRows(prev[which].rows, res.rows),
            page: res.page,
            error: null,
            loadingMore: false,
          },
        }));
        // Nothing to link on first load → open on "All recent" unless the user chose a tab.
        if (which === "unlinked" && offset === 0 && res.rows.length === 0 && !userPickedTab.current) {
          setTab("all");
        }
      } catch (err) {
        const message = loadErrorText(err, "Could not load the punches");
        setLists((prev) => ({
          ...prev,
          [which]: { ...prev[which], error: message, loadingMore: false },
        }));
      }
    },
    [loadErrorText],
  );

  useEffect(() => {
    if (!enabled) return;
    void loadList("unlinked", 0);
    void loadList("all", 0);
  }, [enabled, reloadKey, loadList]);

  function pickTab(next: Tab) {
    userPickedTab.current = true;
    setTab(next);
  }

  function openLink(deviceUserId: string) {
    setLinking(deviceUserId);
    setLinkUserId(suggestStaffForId(deviceUserId, hints, staff ?? []) ?? "");
    setLinkConsent(false);
    setLinkError(null);
  }

  async function submitLink(e: FormEvent, deviceUserId: string) {
    e.preventDefault();
    const member = (staff ?? []).find((s) => s.id === linkUserId);
    if (!member) return;
    if (!member.consent_at && !linkConsent) {
      setLinkError(`Tick the box to confirm ${member.username} agreed to use their fingerprint.`);
      document.getElementById(`att-link-consent-${deviceUserId}`)?.focus();
      return;
    }
    setLinkBusy(true);
    const ok = await onLink(member, deviceUserId, !member.consent_at && linkConsent);
    setLinkBusy(false);
    if (ok) setLinking(null);
  }

  const current = lists[tab];
  const unlinked = lists.unlinked;
  const unlinkedCount = unlinked.page?.count ?? unlinked.rows?.length;
  const groups = groupUnlinked(unlinked.rows ?? []);
  const activeStaff = [...(staff ?? [])]
    .filter((s) => s.is_active)
    .sort((a, b) => a.username.localeCompare(b.username));
  const shown = current.rows?.length ?? 0;

  return (
    <section className="panel" aria-labelledby="att-punches-head">
      <div className="admin-panel-head">
        <h2 id="att-punches-head">Punches</h2>
        <AdminAction
          className="btn btn-ghost"
          icon="refresh"
          label="Refresh punches"
          onClick={() => {
            void loadList("unlinked", 0);
            void loadList("all", 0);
          }}
        />
        <p className="muted">Times are in the shop&rsquo;s time zone.</p>
      </div>

      <AdminTabs<Tab>
        label="Punch lists"
        value={tab}
        onChange={pickTab}
        tabs={[
          { id: "unlinked", label: "Needs linking", count: unlinkedCount },
          { id: "all", label: "All recent" },
        ]}
      />

      <div role="tabpanel" aria-labelledby={`admin-tab-${tab}`}>
        {current.error ? (
          <div className="error" role="alert">
            {current.error}
          </div>
        ) : null}

        {!current.rows ? (
          <p className="muted" role="status">
            {current.error ? "Could not load the punches." : "Loading punches…"}
          </p>
        ) : tab === "unlinked" ? (
          groups.length === 0 ? (
            <AdminEmptyState
              icon="check"
              title="Every punch is linked"
              description="When a device ID punches that no staff member has, it waits here until you link it."
            />
          ) : (
            <ul className="att-punch-list" aria-label="Punches that need linking">
              {groups.map((g) => {
                const known = hintsForId(hints, g.deviceUserId).filter((h) => h.name);
                const selected = activeStaff.find((s) => s.id === linkUserId);
                const replacing =
                  selected && selected.device_user_id && selected.device_user_id !== g.deviceUserId
                    ? selected.device_user_id
                    : null;
                const selectId = `att-link-${g.deviceUserId}`;
                return (
                  <li key={g.deviceUserId} className="att-punch">
                    <div className="att-punch-main">
                      <strong>
                        Device ID {g.deviceUserId}
                        {known.length > 0 ? ` · ${known[0].name}` : ""}
                      </strong>
                      <span className="muted">
                        {g.count} {g.count === 1 ? "punch" : "punches"} · last{" "}
                        {formatDateTime(g.latestAt, "—", PUNCH_TIME)}
                        {g.devices.length > 0 ? ` · ${g.devices.join(", ")}` : ""}
                      </span>
                    </div>
                    {linking !== g.deviceUserId ? (
                      <AdminAction
                        className="btn btn-primary"
                        icon="link"
                        label="Link to staff"
                        showLabel
                        disabled={!canWrite || !staff}
                        onClick={() => openLink(g.deviceUserId)}
                      />
                    ) : (
                      <form className="att-link-form" onSubmit={(e) => void submitLink(e, g.deviceUserId)}>
                        <div className="field">
                          <label htmlFor={selectId}>Staff member for device ID {g.deviceUserId}</label>
                          <select
                            id={selectId}
                            value={linkUserId}
                            onChange={(e) => {
                              setLinkUserId(e.target.value);
                              setLinkConsent(false);
                              setLinkError(null);
                            }}
                          >
                            <option value="">Choose staff…</option>
                            {activeStaff.map((s) => (
                              <option key={s.id} value={s.id}>
                                {s.username}
                                {s.device_user_id ? ` (now ID ${s.device_user_id})` : ""}
                              </option>
                            ))}
                          </select>
                        </div>
                        <AdminAction
                          type="submit"
                          className="btn btn-primary"
                          icon="link"
                          label={linkBusy ? "Linking…" : "Link"}
                          showLabel
                          disabled={!canWrite || linkBusy || !linkUserId}
                        />
                        <AdminAction
                          className="btn btn-ghost"
                          icon="close"
                          label="Cancel"
                          showLabel
                          disabled={linkBusy}
                          onClick={() => setLinking(null)}
                        />
                        {replacing ? (
                          <p className="att-hint">
                            This replaces {selected?.username}&rsquo;s device ID {replacing}. Punches
                            from ID {replacing} will need linking again.
                          </p>
                        ) : null}
                        {selected && !selected.consent_at ? (
                          <label className="att-check" htmlFor={`att-link-consent-${g.deviceUserId}`}>
                            <input
                              id={`att-link-consent-${g.deviceUserId}`}
                              type="checkbox"
                              checked={linkConsent}
                              required
                              aria-required="true"
                              onChange={(e) => {
                                setLinkConsent(e.target.checked);
                                if (e.target.checked) setLinkError(null);
                              }}
                            />
                            <span>{consentSentence(selected.username)}</span>
                          </label>
                        ) : null}
                        {linkError ? (
                          <p className="att-row-error" role="alert">
                            {linkError}
                          </p>
                        ) : null}
                      </form>
                    )}
                  </li>
                );
              })}
            </ul>
          )
        ) : current.rows.length === 0 ? (
          <AdminEmptyState
            icon="fingerprint"
            title="No punches yet"
            description="Once a device is connected, every punch shows here within a minute."
          />
        ) : (
          <ul className="att-punch-list" aria-label="Recent punches">
            {current.rows.map((p) => (
              <li key={p.id} className="att-punch">
                <div className="att-punch-main">
                  <strong>{p.user ? p.user.username : `Device ID ${p.device_user_id}`}</strong>
                  <span className="muted">
                    {formatDateTime(p.punch_at, "—", PUNCH_TIME)}
                    {p.device_label || p.device_serial ? ` · ${p.device_label || p.device_serial}` : ""}
                    {p.user ? ` · ID ${p.device_user_id}` : ""}
                  </span>
                </div>
                <span className="att-badge" data-tone={punchTone(p.status)}>
                  {punchStatusLabel(p)}
                </span>
              </li>
            ))}
          </ul>
        )}

        {current.rows && current.page && (current.page.next_offset !== null || shown > 0) ? (
          <div className="att-more">
            <span className="muted">
              Showing {shown} of {current.page.count} {current.page.count === 1 ? "punch" : "punches"}
            </span>
            {current.page.next_offset !== null ? (
              <AdminAction
                className="btn btn-ghost"
                icon="download"
                label={current.loadingMore ? "Loading…" : "Load more"}
                showLabel
                disabled={current.loadingMore}
                onClick={() => {
                  if (current.page?.next_offset != null) void loadList(tab, current.page.next_offset);
                }}
              />
            ) : null}
          </div>
        ) : null}
      </div>
    </section>
  );
}
