import type { Metadata } from "next";

import { brand } from "@/lib/kds/brand";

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

export default function SectionLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return <div className="kds-shell">{children}</div>;
}
