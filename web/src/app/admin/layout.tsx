import type { Metadata } from "next";

import { WorkbenchLayout } from "@/components/admin/WorkbenchLayout";
import { brand } from "@/lib/admin/brand";

import "@fontsource/fraunces/500.css";
import "@fontsource/fraunces/600.css";
import "@fontsource/fraunces/700.css";
import "@fontsource/ibm-plex-sans/400.css";
import "@fontsource/ibm-plex-sans/500.css";
import "@fontsource/ibm-plex-sans/600.css";

import "./globals.css";
import "./workspace.css";

export const metadata: Metadata = {
  title: `${brand.name} Admin`,
  description: brand.tagline,
};

export default function SectionLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <div className="admin-shell">
      <WorkbenchLayout mode="admin">{children}</WorkbenchLayout>
    </div>
  );
}
