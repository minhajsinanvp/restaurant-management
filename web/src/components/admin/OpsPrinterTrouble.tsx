import { AdminIcon } from "@/components/admin/AdminIcon";
import { opsPrinterTroubleLine } from "@/lib/admin/opsPrintLogs";
import type { OpsPrintAgentsSummary } from "@/lib/admin/opsShops";
import { formatDateTime } from "@/lib/datetime";
import { shopSetupChip } from "@/lib/printSetup";

type Props = {
  summary: OpsPrintAgentsSummary | null | undefined;
  /** `line`: one red line on a shop card. `banner`: red box on top of Superadmin → shop → Printers. */
  variant?: "line" | "banner";
  /** Shop timezone for "since …" on the banner. */
  timeZone?: string;
};

/** Printer trouble (print-jobs.md § Print app log + printer trouble). Renders nothing when fine. */
export function OpsPrinterTrouble({ summary, variant = "line", timeZone }: Props) {
  const text = opsPrinterTroubleLine(summary);
  if (!text) return null;
  if (variant === "line") {
    return (
      <span className="admin-entity-card-meta ops-printer-trouble">
        <AdminIcon name="warning" /> <span className="printer-map-sr">Printer trouble: </span>
        {text}
      </span>
    );
  }
  const since = summary?.trouble?.since;
  return (
    <div className="ops-printer-trouble-banner" role="alert">
      <AdminIcon name="warning" />
      <span>
        <strong>{text}</strong>
        {since && (summary?.trouble?.failed_30m || 0) > 0 ? (
          <span className="ops-printer-trouble-since">
            {" "}
            · since {formatDateTime(since, "", timeZone ? { timeZone } : undefined)}
          </span>
        ) : null}
        <span className="ops-printer-trouble-hint">
          Press Get log on the printer below to see what the print app did.
        </span>
      </span>
    </div>
  );
}

/** Shop card chip "Printers: all set" / "Printers: 2 to do" (needs `setup_todo` on the summary). */
export function OpsSetupChip({ summary }: { summary: OpsPrintAgentsSummary | null | undefined }) {
  if (!summary || !summary.total) return null;
  const chip = shopSetupChip([summary.setup_todo]);
  if (!chip) return null;
  return (
    <span className="admin-entity-card-meta ops-setup-chip" data-all-set={chip.allSet}>
      {chip.text}
    </span>
  );
}
