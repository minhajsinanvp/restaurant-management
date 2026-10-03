"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminShell } from "@/components/admin/AdminShell";
import { ShopDashboard } from "@/components/admin/ShopDashboard";
import { api, ApiError } from "@/lib/admin/api";
import { useAdminSession } from "@/lib/admin/useAdminSession";

type OnboardingStatus = {
  all_required_done: boolean;
  dismissed: boolean;
  trial_status: string;
  days_left: number | null;
};

export default function AdminDashboardPage() {
  const router = useRouter();
  const session = useAdminSession();
  const [trial, setTrial] = useState<{
    trial_status?: string;
    days_left?: number | null;
  }>({});

  const gate = useCallback(async () => {
    try {
      const status = await api<OnboardingStatus>("/onboarding/");
      if (!status.all_required_done && !status.dismissed) {
        router.replace("/admin");
        return;
      }
      setTrial({
        trial_status: status.trial_status,
        days_left: status.days_left,
      });
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/admin/login");
      }
    }
  }, [router]);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/admin/login");
      return;
    }
    void gate();
  }, [gate, router, session.ready, session.token]);

  return (
    <AdminShell>
      <ShopDashboard trial={trial} />
    </AdminShell>
  );
}
