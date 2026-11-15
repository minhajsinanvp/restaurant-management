import type { SVGProps } from "react";

/** Single path `d`, or several for clearer compound icons. */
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
  edit: "m16 3 5 5-12 12-6 1 1-6Z M14 5l5 5",
  trash: "M3 6h18 M9 6V3h6v3 M5 6l1 15h12l1-15 M10 10v7 M14 10v7",
  plus: "M12 5v14 M5 12h14",
  save: "M5 3h12l4 4v14H3V3Z M7 3v6h10V3 M7 21v-8h10v8",
  refresh: "M20 7v5h-5 M4 17v-5h5 M6 6a8 8 0 0 1 13 1l1 5 M4 12l1 5a8 8 0 0 0 13 1",
  power: "M12 2v10 M6 5a9 9 0 1 0 12 0",
  block: "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0 M6 6l12 12",
  unlock: "M6 10h12v11H6Z M9 10V6a4 4 0 0 1 8 0 M12 14v3",
  star: "m12 3 2.8 5.7 6.2.9-4.5 4.4 1.1 6.2-5.6-3-5.6 3 1.1-6.2L3 9.6l6.2-.9Z",
  mail: "M3 5h18v14H3Z m0 1 9 7 9-7",
  link: "m10 13 4-4 M8 16l-1 1a4 4 0 0 1-6-6l5-5a4 4 0 0 1 6 0 M16 8l1-1a4 4 0 0 1 6 6l-5 5a4 4 0 0 1-6 0",
  variants: "M4 4h6v6H4Z M14 4h6v6h-6Z M4 14h6v6H4Z M17 14v6 M14 17h6",
  download: "M12 3v12 m-5-5 5 5 5-5 M4 16v5h16v-5",
  /** Printer — Reports → Print sales statement */
  print: "M7 9V3h10v6 M7 18H4v-8h16v8h-3 M7 14h10v7H7Z",
  upload: "M12 21V9 m-5 5 5-5 5 5 M4 3h16",
  image: "M4 5h16v14H4Z M8 11a2 2 0 1 0 0-4 2 2 0 0 0 0 4Z m12 8-5-6-4 5-2-2-5 3",
  calendar: "M3 5h18v16H3Z M7 3v4 M17 3v4 M3 10h18 M7 14h3 M14 14h3",
  transfer: "M3 7h18 m-4-4 4 4-4 4 M21 17H3 m4-4-4 4 4 4",
  receive: "M12 3v11 m-4-4 4 4 4-4 M5 10H3v11h18V10h-2 M3 16h5l2 2h4l2-2h5",
  copy: "M8 8h11v13H8z M5 16H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h11a1 1 0 0 1 1 1v1",
  warning: "m12 3 10 18H2Z M12 9v5 M12 17h.01",
  back: "M19 12H5 m6-6-6 6 6 6",
  /** Pulse line — Superadmin → Activity */
  activity: "M3 12h4l3-8 4 16 3-8h4",
  /** Collapse sidebar to icon rail */
  sidebarCollapse: "M4 4h16v16H4z M10 4v16 M14 9l-3 3 3 3",
  /** Expand sidebar to labeled nav */
  sidebarExpand: "M4 4h16v16H4z M10 4v16 M13 9l3 3-3 3",
  /** Stacked banknotes */
  cash: [
    "M4 9h14a2 2 0 0 1 2 2v7H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2Z",
    "M7 9V7.5A1.5 1.5 0 0 1 8.5 6H20a2 2 0 0 1 2 2v7.5",
    "M11 14.5a2 2 0 1 0 0-4 2 2 0 0 0 0 4Z",
  ],
  /** Wallet with a coin slot — Payroll */
  wallet: [
    "M4 7h15a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h11v3",
    "M16 12h5v4h-5a2 2 0 0 1 0-4Z",
  ],
  /** Phone + scan marks — UPI / QR pay */
  upi: [
    "M8 2.5h8a1.5 1.5 0 0 1 1.5 1.5v16A1.5 1.5 0 0 1 16 21.5H8A1.5 1.5 0 0 1 6.5 20V4A1.5 1.5 0 0 1 8 2.5Z",
    "M10 6.5h4",
    "M9.5 10h2.5v2.5H9.5Z",
    "M14 10h.5",
    "M14 12.5h.5",
    "M9.5 15h.5",
    "M12 15h2.5v.5",
    "M12 18.5h.01",
  ],
  /** Payment card */
  card: [
    "M3 7h18v11a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V7Z",
    "M3 10.5h18",
    "M6.5 15.5h4",
    "M14.5 15.5h3.5",
  ],
  /** Fingerprint — biometric attendance devices */
  fingerprint: [
    "M12 10a2 2 0 0 0-2 2c0 1.02-.1 2.51-.26 4",
    "M14 13.12c0 2.38 0 6.38-1 8.88",
    "M17.29 21.02c.12-.6.43-2.3.5-3.02",
    "M2 12a10 10 0 0 1 18-6",
    "M2 16h.01",
    "M21.8 16c.2-2 .131-5.354 0-6",
    "M5 19.5C5.5 18 6 15 6 12a6 6 0 0 1 .34-2",
    "M8.65 22c.21-.66.45-1.32.57-2",
    "M9 6.8a6 6 0 0 1 9 5.2v2",
  ],
  /** Password box with ** — set a staff password */
  password: [
    "M4 7h16a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2Z",
    "M7 10.5v3 M5.7 11.25l2.6 1.5 M5.7 12.75l2.6-1.5",
    "M12 10.5v3 M10.7 11.25l2.6 1.5 M10.7 12.75l2.6-1.5",
    "M16.5 13.5h2",
  ],
  /** Lock + refresh arc — reset password */
  resetPassword: [
    "M8 11h8v9H8Z",
    "M10 11V8.5a2 2 0 0 1 4 0V11",
    "M12 15.5v1.5",
    "M18.5 4.5a4 4 0 0 1 2.5 3.5",
    "M21 4.5v3h-3",
  ],
  /** Dining table with a chair each side — Tables, All tables */
  table: ["M4 5v14 M4 14h4v5", "M20 5v14 M20 14h-4v5", "M7.5 10h9 M12 10v9 M9.5 19h5"],
  /** Order slip on a clipboard — Orders, open orders */
  orders: [
    "M9 3h6v3H9Z",
    "M7.5 4.5H6A1.5 1.5 0 0 0 4.5 6v14A1.5 1.5 0 0 0 6 21.5h12a1.5 1.5 0 0 0 1.5-1.5V6A1.5 1.5 0 0 0 18 4.5h-1.5",
    "M8 11h8 M8 15h5",
  ],
  /** Main shop with two branches — Branches */
  branches: ["M9 2h6v5H9Z", "M3 17h6v5H3Z M15 17h6v5h-6Z", "M12 7v5 M6 17v-5h12v5"],
  /** Shop front with awning — Shop profile, All shops */
  store: [
    "M4.5 4h15L21 9H3Z",
    "M3 9a3 3 0 0 0 6 0 3 3 0 0 0 6 0 3 3 0 0 0 6 0",
    "M5 11.5V21h14v-9.5",
    "M10 21v-5h4v5",
  ],
  /** Delivery truck — Suppliers */
  truck: [
    "M3 6h11v10H3Z",
    "M14 9h4l3 3.5V16h-7",
    "M5 18a2 2 0 1 0 4 0 2 2 0 1 0-4 0 M15 18a2 2 0 1 0 4 0 2 2 0 1 0-4 0",
  ],
  /** Shopping cart — Purchase orders */
  cart: [
    "M2 3h2.5l2.6 12.2a1 1 0 0 0 1 .8h9.4a1 1 0 0 0 1-.8L20.5 7H5.6",
    "M8 20.5a1 1 0 1 0 2 0 1 1 0 1 0-2 0 M16 20.5a1 1 0 1 0 2 0 1 1 0 1 0-2 0",
  ],
  /** Torn-off bill — Bills & refunds */
  receipt: ["M5 3h14v18l-2.5-1.5L14 21l-2-1.5L10 21l-2.5-1.5L5 21Z", "M8.5 8h7 M8.5 12h7 M8.5 16h4"],
  /** Percent sign — Tax */
  percent: [
    "M19 5 5 19",
    "M6.5 9a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5Z",
    "M17.5 20a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5Z",
  ],
  /** Clock with a back arrow — Audit log */
  history: ["M3 12a9 9 0 1 0 2.6-6.4L3 8", "M3 3v5h5", "M12 7v5l3.5 2"],
  /** Person in a circle — Account */
  user: [
    "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z",
    "M12 13a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z",
    "M6.2 18.6a7 7 0 0 1 11.6 0",
  ],
  /** Printer — Printer pages */
  printer: [
    "M6 9V3h12v6",
    "M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2",
    "M6 14h12v7H6Z",
  ],
  /** Till with screen and keys — Open POS */
  till: ["M8 3h8v6H8Z", "M5 9h14v6", "M3 15h18v6H3Z", "M8 12h.01 M12 12h.01 M16 12h.01", "M10 18h4"],
  /** Chef's hat — KDS (kitchen screen) */
  chef: [
    "M17 21a1 1 0 0 0 1-1v-5.35c0-.46.32-.84.73-1.04a4 4 0 0 0-2.14-7.59 5 5 0 0 0-9.18 0 4 4 0 0 0-2.14 7.59c.41.2.73.58.73 1.04V20a1 1 0 0 0 1 1Z",
    "M6 17h12",
  ],
  /** Inbox tray — Enquiries */
  inbox: [
    "M22 12h-6l-2 3h-4l-2-3H2",
    "M5.5 5 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.5-7Z",
  ],
  /** Sun going down — Day close */
  sunset: ["M3 18h18 M8 21h8", "M7 18a5 5 0 0 1 10 0", "M12 3v5 M9.5 5.5 12 8l2.5-2.5", "M4.5 11.5l1.4 1.4 M19.5 11.5l-1.4 1.4"],
} as const;

export type AdminIconName = keyof typeof paths;

export function AdminIcon({
  name,
  ...props
}: SVGProps<SVGSVGElement> & { name: AdminIconName }) {
  const def = paths[name];
  const parts = (Array.isArray(def) ? def : [def]) as string[];
  return (
    <svg
      width="20"
      height="20"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      {...props}
    >
      {parts.map((d) => (
        <path key={d} d={d} />
      ))}
    </svg>
  );
}
