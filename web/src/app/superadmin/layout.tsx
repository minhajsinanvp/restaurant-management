import type { Metadata } from "next";

import { WorkbenchLayout } from "@/components/admin/WorkbenchLayout";
import { brand } from "@/lib/admin/brand";

import "@fontsource/fraunces/500.css";
import "@fontsource/fraunces/600.css";
import "@fontsource/fraunces/700.css";
import "@fontsource/ibm-plex-sans/400.css";
import "@fontsource/ibm-plex-sans/500.css";
import "@fontsource/ibm-plex-sans/600.css";

import "../admin/globals.css";
import "../admin/workspace.css";

export const metadata: Metadata = {
  title: `${brand.name} Superadmin`,
  description: "MeelMate platform operations",
};

export default function SuperadminLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <div className="admin-shell">
      <WorkbenchLayout mode="ops">{children}</WorkbenchLayout>
    </div>
  );
}
