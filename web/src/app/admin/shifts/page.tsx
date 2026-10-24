"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { api, ApiError } from "@/lib/admin/api";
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

/** Shifts opened / closed by a fingerprint device (biometric.md) get a small badge. */
function SourceBadge({ source }: { source: string }) {
  if (source !== "biometric") return null;
  return (
    <>
      {" "}
      <span className="admin-status" title="Clocked by a fingerprint device">
        Fingerprint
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

export default function ShiftsPage() {
  const router = useRouter();
  const session = useAdminSession();
  const [openRows, setOpenRows] = useState<StaffShift[]>([]);
  const [recent, setRecent] = useState<StaffShift[]>([]);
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
  }, [router]);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/admin/login");
      return;
    }
    void load();
  }, [load, router, session.ready, session.token]);

  return (
    <>

      <p className="muted">Who is on duty now · closed shifts today.</p>
      {error ? <div className="error">{error}</div> : null}

      <section className="panel" style={{ marginTop: "1rem" }}>
        <h2>On duty ({openRows.length})</h2>
        {openRows.length === 0 ? (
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
        {recent.length === 0 ? (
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
