"use client";

import { useParams, useRouter } from "next/navigation";
import { useEffect } from "react";

import { CreditNoteSlip } from "@/components/bills/CreditNoteSlip";
import { api } from "@/lib/pos/api";
import { usePosSession } from "@/lib/pos/usePosSession";

/** Printable credit note (58/80 mm) — credit-notes.md. */
export default function PosCreditNotePage() {
  const params = useParams<{ noteId: string }>();
  const router = useRouter();
  const session = usePosSession();

  useEffect(() => {
    if (session.ready && !session.token) router.replace("/pos/login");
  }, [router, session.ready, session.token]);

  if (!session.ready || !session.token) return null;
  return <CreditNoteSlip api={api} noteId={params.noteId} backHref="/pos/bills" />;
}
