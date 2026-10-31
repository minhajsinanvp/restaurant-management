"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminTabs } from "@/components/admin/AdminTabs";
import { AttendanceDayView } from "@/components/admin/attendance/AttendanceDayView";
import { AttendanceRequestsView } from "@/components/admin/attendance/AttendanceRequestsView";
import { AttendanceSetup } from "@/components/admin/attendance/AttendanceSetup";
import { AttendanceSummaryView } from "@/components/admin/attendance/AttendanceSummaryView";
import { useAdminSession } from "@/lib/admin/useAdminSession";
import { attendanceTabFromSearch, type AttendanceTab } from "@/lib/attendance";
import { fetchWaitingCount } from "@/lib/attendanceFix";

import "@/styles/attendance.css";

/**
 * Admin → Attendance (feature `hr.biometric`, owner / manager). Opens on the attendance table:
 * Day (default) · Summary · Requests (staff asks, with the waiting count) · Devices & setup
 * (staff-shifts.md § Clients, biometric.md § Shop API). Deep links: `?tab=day|summary|requests|setup`.
 */

type Tab = AttendanceTab;

export default function AttendancePage() {
  const router = useRouter();
  const session = useAdminSession();
  const signedIn = session.ready && !!session.token;
  const [tab, setTab] = useState<Tab>("day");
  const [waiting, setWaiting] = useState<number | null>(null);

  useEffect(() => {
    if (session.ready && !session.token) router.replace("/admin/login");
  }, [router, session.ready, session.token]);

  useEffect(() => {
    setTab(attendanceTabFromSearch(window.location.search));
  }, []);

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

  function pickTab(next: Tab) {
    setTab(next);
    const url = new URL(window.location.href);
    if (next === "day") url.searchParams.delete("tab");
    else url.searchParams.set("tab", next);
    window.history.replaceState(null, "", `${url.pathname}${url.search}${url.hash}`);
  }

  return (
    <>
      <AdminTabs<Tab>
        label="Attendance"
        value={tab}
        onChange={pickTab}
        tabs={[
          { id: "day", label: "Day" },
          { id: "summary", label: "Summary" },
          { id: "requests", label: "Requests", count: waiting ? waiting : undefined },
          { id: "setup", label: "Devices & setup" },
        ]}
      />
      <div role="tabpanel" aria-labelledby={`admin-tab-${tab}`}>
        {tab === "day" ? <AttendanceDayView enabled={signedIn} /> : null}
        {tab === "summary" ? <AttendanceSummaryView enabled={signedIn} /> : null}
        {tab === "requests" ? <AttendanceRequestsView enabled={signedIn} onWaitingChange={setWaiting} /> : null}
        {tab === "setup" ? <AttendanceSetup /> : null}
      </div>
    </>
  );
}
