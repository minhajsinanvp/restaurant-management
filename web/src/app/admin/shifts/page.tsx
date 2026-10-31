"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { AdminListSkeleton } from "@/components/admin/AdminListSkeleton";
import { AdminTabs } from "@/components/admin/AdminTabs";
import { AttendanceDayView } from "@/components/admin/attendance/AttendanceDayView";
import { AttendanceRequestsView } from "@/components/admin/attendance/AttendanceRequestsView";
import { AttendanceSummaryView } from "@/components/admin/attendance/AttendanceSummaryView";
import { api, ApiError } from "@/lib/admin/api";
import { fetchWaitingCount } from "@/lib/attendanceFix";
import { useAdminSession } from "@/lib/admin/useAdminSession";
import { formatDateTime, todayYmd } from "@/lib/datetime";

type StaffShift = {
  id: string;
  user_email: string;
  user_username: string;
  user_role: string;
  clocked_in_at: string;
  clocked_out_at: string | null;
  is_open: boolean;
  duration_seconds: number | null;
  source: string;
};

const SOURCE_BADGES: Record<string, { label: string; title: string }> = {
  biometric: { label: "Fingerprint", title: "Clocked by a fingerprint device" },
  admin: { label: "Added by admin", title: "Added in Admin by the owner or a manager" },
  request: { label: "Request", title: "Asked from the phone app and approved in Admin" },
};

/** Shifts not clocked on the POS (fingerprint, added in Admin, an approved request) get a small badge. */
function SourceBadge({ source }: { source: string }) {
  const badge = SOURCE_BADGES[source];
  if (!badge) return null;
  return (
    <>
      {" "}
      <span className="admin-status" title={badge.title}>
        {badge.label}
      </span>
    </>
  );
}

function formatDuration(sec: number | null) {
  if (sec == null) return "—";
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  if (h > 0) return `${h}h ${m}m`;
  return `${m}m`;
}

/** "Today" (who is on duty + closed today), the attendance report, or staff requests (staff-shifts.md). */
type ShiftsTab = "today" | "report" | "requests";

/** Deep link: `/admin/shifts?tab=report|requests`. */
function tabFromSearch(search: string): ShiftsTab {
  const t = new URLSearchParams(search).get("tab");
  return t === "report" || t === "requests" ? t : "today";
}

export default function ShiftsPage() {
  const router = useRouter();
  const session = useAdminSession();
  const [tab, setTab] = useState<ShiftsTab>("today");
  const [waiting, setWaiting] = useState<number | null>(null);
  const [openRows, setOpenRows] = useState<StaffShift[]>([]);
  const [recent, setRecent] = useState<StaffShift[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const today = todayYmd();
      const [onDuty, all] = await Promise.all([
        api<StaffShift[]>("/shifts/?mine=0&open=1"),
        api<StaffShift[]>(`/shifts/?mine=0&from=${today}&to=${today}`),
      ]);
      setOpenRows(onDuty);
      setRecent(all.filter((s) => !s.is_open));
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/admin/login");
        return;
      }
      setError(err instanceof ApiError ? err.message : "Load failed");
    }
    setLoaded(true);
  }, [router]);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/admin/login");
      return;
    }
    void load();
  }, [load, router, session.ready, session.token]);

  useEffect(() => {
    setTab(tabFromSearch(window.location.search));
  }, []);

  const signedIn = session.ready && !!session.token;
  useEffect(() => {
    if (!signedIn) return;
    let live = true;
    fetchWaitingCount()
      .then((n) => live && setWaiting(n))
      .catch(() => undefined); // the badge is a hint; the tab still opens
    return () => {
      live = false;
    };
  }, [signedIn]);

  function pickTab(next: ShiftsTab) {
    setTab(next);
    const url = new URL(window.location.href);
    if (next !== "today") url.searchParams.set("tab", next);
    else url.searchParams.delete("tab");
    window.history.replaceState(null, "", `${url.pathname}${url.search}${url.hash}`);
  }

  return (
    <>
      <AdminTabs<ShiftsTab>
        label="Staff shifts"
        value={tab}
        onChange={pickTab}
        tabs={[
          { id: "today", label: "Today" },
          { id: "report", label: "Attendance report" },
          { id: "requests", label: "Requests", count: waiting ? waiting : undefined },
        ]}
      />

      <div role="tabpanel" aria-labelledby={`admin-tab-${tab}`}>
        {tab === "report" ? (
          <AttendanceReport enabled={signedIn} />
        ) : tab === "requests" ? (
          <AttendanceRequestsView enabled={signedIn} onWaitingChange={setWaiting} />
        ) : (
          <TodayShifts openRows={openRows} recent={recent} error={error} loaded={loaded} />
        )}
      </div>
    </>
  );
}

type ReportView = "day" | "summary";

/**
 * "Attendance report" (staff-shifts.md § Clients): the same Day / Summary views as Admin →
 * Attendance, for shops that clock in on the POS without a device. Only the report endpoint is
 * called (it carries its own `rules`), never the biometric settings.
 */
function AttendanceReport({ enabled }: { enabled: boolean }) {
  const [view, setView] = useState<ReportView>("day");
  return (
    <>
      <AdminTabs<ReportView>
        className="att-subtabs"
        label="Attendance report"
        value={view}
        onChange={setView}
        tabs={[
          { id: "day", label: "Day" },
          { id: "summary", label: "Summary" },
        ]}
      />
      <div role="tabpanel" aria-labelledby={`admin-tab-${view}`}>
        {view === "day" ? (
          <AttendanceDayView enabled={enabled} idPrefix="shift-day" />
        ) : (
          <AttendanceSummaryView enabled={enabled} idPrefix="shift-sum" />
        )}
      </div>
    </>
  );
}

/** The "Today" tab: who is on duty now and the shifts closed today. */
function TodayShifts({
  openRows,
  recent,
  error,
  loaded,
}: {
  openRows: StaffShift[];
  recent: StaffShift[];
  error: string | null;
  /** False until the first answer: the lists show grey rows, not "Nobody on duty". */
  loaded: boolean;
}) {
  return (
    <>
      <p className="muted">Who is on duty now · closed shifts today.</p>
      {error ? <div className="error">{error}</div> : null}

      <section className="panel" style={{ marginTop: "1rem" }}>
        <h2>On duty{loaded ? ` (${openRows.length})` : ""}</h2>
        {!loaded ? (
          <AdminListSkeleton rows={2} />
        ) : openRows.length === 0 ? (
          <AdminEmptyState
            icon="team"
            title="Nobody on duty"
            description="Staff clock in from POS. Open shifts will show here."
          />
        ) : (
          <ul className="lines">
            {openRows.map((s) => (
              <li key={s.id}>
                <span>
                  <strong>{s.user_username || s.user_email}</strong>
                  <SourceBadge source={s.source} />
                  <span className="muted">
                    {" "}
                    · {s.user_role} · since {formatDateTime(s.clocked_in_at)}
                  </span>
                </span>
                <span className="muted">open</span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="panel" style={{ marginTop: "1rem" }}>
        <h2>Closed today</h2>
        {!loaded ? (
          <AdminListSkeleton rows={3} />
        ) : recent.length === 0 ? (
          <AdminEmptyState
            icon="check"
            title="No closed shifts today"
            description="When staff clock out, today’s closed shifts list here."
          />
        ) : (
          <ul className="lines">
            {recent.map((s) => (
              <li key={s.id}>
                <span>
                  <strong>{s.user_username || s.user_email}</strong>
                  <SourceBadge source={s.source} />
                  <span className="muted">
                    {" "}
                    · {formatDateTime(s.clocked_in_at)}
                    {s.clocked_out_at
                      ? ` → ${formatDateTime(s.clocked_out_at)}`
                      : ""}
                  </span>
                </span>
                <span>{formatDuration(s.duration_seconds)}</span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}
