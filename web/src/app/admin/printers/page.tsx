"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { AdminGuard } from "@/components/admin/AdminGuard";

/** Printers are platform-managed — shop admin no longer configures them here. */
export default function PrintersRedirectPage() {
  const router = useRouter();
  useEffect(() => {
    router.replace("/admin/settings");
  }, [router]);

  return (
    <AdminGuard>
      <p className="meta-line">Printers are configured by platform support.</p>
    </AdminGuard>
  );
}
