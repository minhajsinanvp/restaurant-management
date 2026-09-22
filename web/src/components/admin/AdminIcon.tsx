import type { SVGProps } from "react";

const paths = {
  overview: "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  restaurant: "M4 3v6a3 3 0 0 0 6 0V3 M7 3v18 M20 21V3c-4 2-5 6-5 10h5",
  menu: "M5 3h12a2 2 0 0 1 2 2v16H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Z M7 3v18 M11 8h4 M11 12h4",
  inventory: "m3 7 9-4 9 4v10l-9 4-9-4Z M3 7l9 4 9-4 M12 11v10 M7 5l10 4",
  team: "M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2 M16 3a4 4 0 0 1 0 8 M22 21v-2a4 4 0 0 0-3-3.87 M13 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0",
  reports: "M4 3v18h17 M9 16v-4 M14 16V8 M19 16V5",
  settings: "M4 7h16 M4 17h16 M9 4v6 M15 14v6",
  arrow: "M5 12h14 M13 6l6 6-6 6",
  lock: "M6 10h12a1 1 0 0 1 1 1v9H5v-9a1 1 0 0 1 1-1Z M8 10V6a4 4 0 0 1 8 0v4 M12 14v3",
  eye: "M2 12s3-7 10-7 10 7 10 7-3 7-10 7S2 12 2 12Z M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0",
  close: "M6 6l12 12 M6 18 18 6",
  bars: "M4 6h16 M4 12h16 M4 18h16",
  logout: "M9 4H4v16h5 M9 12h12 M17 8l4 4-4 4",
  check: "m5 12 4 4L19 6",
} as const;

export type AdminIconName = keyof typeof paths;

export function AdminIcon({ name, ...props }: SVGProps<SVGSVGElement> & { name: AdminIconName }) {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" {...props}>
      <path d={paths[name]} />
    </svg>
  );
}
