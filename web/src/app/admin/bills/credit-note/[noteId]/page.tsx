"use client";

import { useParams, useRouter } from "next/navigation";
import { useEffect } from "react";

import { CreditNoteSlip } from "@/components/bills/CreditNoteSlip";
import { api } from "@/lib/admin/api";
import { useAdminSession } from "@/lib/admin/useAdminSession";

/** Printable credit note from Admin (same slip as POS). */
export default function AdminCreditNotePage() {
  const params = useParams<{ noteId: string }>();
  const router = useRouter();
  const session = useAdminSession();

  useEffect(() => {
    if (session.ready && !session.token) router.replace("/admin/login");
  }, [router, session.ready, session.token]);

  if (!session.ready || !session.token) return null;
  return <CreditNoteSlip api={api} noteId={params.noteId} backHref="/admin/bills" />;
}
