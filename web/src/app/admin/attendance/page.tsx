"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminTabs } from "@/components/admin/AdminTabs";
import { AttendanceDayView } from "@/components/admin/attendance/AttendanceDayView";
import { AttendanceSetup } from "@/components/admin/attendance/AttendanceSetup";
import { AttendanceSummaryView } from "@/components/admin/attendance/AttendanceSummaryView";
import { useAdminSession } from "@/lib/admin/useAdminSession";
import { attendanceTabFromSearch, type AttendanceTab } from "@/lib/attendance";

import "@/styles/attendance.css";

/**
 * Admin → Attendance (feature `hr.biometric`, owner / manager). Opens on the attendance table:
 * Day (default) · Summary · Devices & setup (staff-shifts.md § Clients, biometric.md § Shop API).
 * Deep links: `?tab=day|summary|setup`.
 */

type Tab = AttendanceTab;

export default function AttendancePage() {
  const router = useRouter();
  const session = useAdminSession();
  const signedIn = session.ready && !!session.token;
  const [tab, setTab] = useState<Tab>("day");

  useEffect(() => {
    if (session.ready && !session.token) router.replace("/admin/login");
  }, [router, session.ready, session.token]);

  useEffect(() => {
    setTab(attendanceTabFromSearch(window.location.search));
  }, []);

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
          { id: "setup", label: "Devices & setup" },
        ]}
      />
      <div role="tabpanel" aria-labelledby={`admin-tab-${tab}`}>
        {tab === "day" ? <AttendanceDayView enabled={signedIn} /> : null}
        {tab === "summary" ? <AttendanceSummaryView enabled={signedIn} /> : null}
        {tab === "setup" ? <AttendanceSetup /> : null}
      </div>
    </>
  );
}
