"use client";

import { useParams, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect } from "react";

/** Legacy dine-in URL → order-centric ticket. */
function RedirectInner() {
  const params = useParams<{ id: string }>();
  const search = useSearchParams();
  const router = useRouter();
  const orderId = search.get("order");

  useEffect(() => {
    if (orderId) {
      router.replace(`/pos/ticket/${orderId}`);
      return;
    }
    router.replace("/pos/floor");
  }, [orderId, params.id, router]);

  return <main className="main muted">Opening ticket…</main>;
}

export default function TableTicketRedirect() {
  return (
    <Suspense fallback={<main className="main muted">Loading ticket…</main>}>
      <RedirectInner />
    </Suspense>
  );
}
