import type { Metadata } from "next";

import "./hub.css";

export const metadata: Metadata = {
  title: "MeelMate",
  description: "POS, kitchen, shop admin, and MeelMate ops",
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
