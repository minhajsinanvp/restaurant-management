import type { Metadata } from "next";

import { brand } from "@/lib/pos/brand";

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

export default function SectionLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return <div className="pos-shell">{children}</div>;
}
