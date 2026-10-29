import type { Metadata, Viewport } from "next";

import { PosModuleGate } from "@/components/pos/PosModuleGate";
import { brand } from "@/lib/pos/brand";
import { PWA_THEME_COLOR } from "@/lib/pwa/config";
import { ServiceWorkerRegistrar } from "@/lib/pwa/ServiceWorkerRegistrar";

import "@fontsource/archivo-narrow/500.css";
import "@fontsource/archivo-narrow/600.css";
import "@fontsource/archivo-narrow/700.css";
import "@fontsource/source-sans-3/400.css";
import "@fontsource/source-sans-3/500.css";
import "@fontsource/source-sans-3/600.css";
import "@fontsource/source-sans-3/700.css";

import "./globals.css";

export const metadata: Metadata = {
  title: `${brand.name} POS`,
  description: brand.tagline,
};

export const viewport: Viewport = {
  themeColor: PWA_THEME_COLOR,
};

export default function SectionLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <div className="pos-shell">
      <PosModuleGate>{children}</PosModuleGate>
      <ServiceWorkerRegistrar />
    </div>
  );
}
