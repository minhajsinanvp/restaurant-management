import type { Metadata } from "next";
import { Bebas_Neue, IBM_Plex_Sans } from "next/font/google";

import { brand } from "@/lib/kds/brand";

import "./globals.css";

const display = Bebas_Neue({
  subsets: ["latin"],
  weight: "400",
  variable: "--font-display",
});

const body = IBM_Plex_Sans({
  subsets: ["latin"],
  weight: ["400", "500", "600", "700"],
  variable: "--font-body",
});

export const metadata: Metadata = {
  title: `${brand.name} KDS`,
  description: brand.tagline,
};

export default function SectionLayout({
  children,
}: Readonly<{ children: React.ReactNode }> ) {
  return (
    <div className={`${display.variable} ${body.variable} kds-shell`}>
      {children}
    </div>
  );
}
