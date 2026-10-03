import type { Metadata } from "next";

import "./hub.css";

export const metadata: Metadata = {
  title: "MeelMate",
  description: "Restaurant management — request a shop or sign in to admin",
};

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
