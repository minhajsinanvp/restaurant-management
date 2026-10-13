"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { AdminShell } from "@/components/admin/AdminShell";
import { BillHistory } from "@/components/bills/BillHistory";
import { api } from "@/lib/admin/api";
import { useAdminSession } from "@/lib/admin/useAdminSession";

/** Admin bill history: search, reprint (DUPLICATE), refund / credit note. */
export default function AdminBillsPage() {
  const router = useRouter();
  const session = useAdminSession();

  useEffect(() => {
    if (session.ready && !session.token) router.replace("/admin/login");
  }, [router, session.ready, session.token]);

  return (
    <AdminShell>
      {session.ready && session.token ? <BillHistory api={api} surface="admin" /> : null}
    </AdminShell>
  );
}
