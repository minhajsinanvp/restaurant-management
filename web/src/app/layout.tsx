import type { Metadata } from "next";

import { MONITORING_ENABLED } from "@/lib/monitoring";
import { MonitoringInit } from "@/lib/monitoring/MonitoringInit";

import "./hub.css";

export const metadata: Metadata = {
  title: "MeelMate",
  description: "Restaurant management — request a shop or sign in to admin",
  applicationName: "MeelMate",
  icons: {
    icon: [
      { url: "/favicon.ico", sizes: "any" },
      { url: "/icons/favicon-32.png", type: "image/png", sizes: "32x32" },
      { url: "/icons/icon-192.png", type: "image/png", sizes: "192x192" },
    ],
    apple: [{ url: "/icons/apple-touch-icon.png", sizes: "180x180" }],
  },
  appleWebApp: {
    capable: true,
    title: "MeelMate",
    statusBarStyle: "black-translucent",
  },
};

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>
        {children}
        {MONITORING_ENABLED ? <MonitoringInit /> : null}
      </body>
    </html>
  );
}
