import type { Metadata, Viewport } from "next";

import { brand } from "@/lib/kds/brand";
import { PWA_THEME_COLOR } from "@/lib/pwa/config";
import { ServiceWorkerRegistrar } from "@/lib/pwa/ServiceWorkerRegistrar";

import "@fontsource/bebas-neue/400.css";
import "@fontsource/ibm-plex-sans/400.css";
import "@fontsource/ibm-plex-sans/500.css";
import "@fontsource/ibm-plex-sans/600.css";
import "@fontsource/ibm-plex-sans/700.css";

import "./globals.css";

export const metadata: Metadata = {
  title: `${brand.name} KDS`,
  description: brand.tagline,
};

export const viewport: Viewport = {
  themeColor: PWA_THEME_COLOR,
};

export default function SectionLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <div className="kds-shell">
      {children}
      <ServiceWorkerRegistrar />
    </div>
  );
}
