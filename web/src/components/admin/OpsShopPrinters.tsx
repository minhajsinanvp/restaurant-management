"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { AdminIcon } from "@/components/admin/AdminIcon";
import { OpsBillLogo } from "@/components/admin/OpsBillLogo";
import { OpsBillLook } from "@/components/admin/OpsBillLook";
import { OpsBillPrinting } from "@/components/admin/OpsBillPrinting";
import { OpsKotSections } from "@/components/admin/OpsKotSections";
import {
  PrinterLogPanel,
  PrintLogViewer,
  useLogText,
  usePrintAgentLogs,
  type LogViewTarget,
} from "@/components/admin/OpsPrinterLogs";
import { OpsPrinterTrouble } from "@/components/admin/OpsPrinterTrouble";
import { PaperUseReport } from "@/components/admin/PaperUseReport";
import { PrinterSetupChecklist } from "@/components/admin/PrinterSetupChecklist";
import { PrinterTickBox } from "@/components/admin/PrinterTickBox";
import { api, ApiError } from "@/lib/admin/api";
import { downloadPrintLog, printLogFileName, type OpsAgentLogRow } from "@/lib/admin/opsPrintLogs";
import { opsApi, type OpsPrintAgentsSummary, type OpsShop } from "@/lib/admin/opsShops";
import {
  capabilityLines,
  defaultRollLengthM,
  paperLine,
  parseRollLength,
  parseWarnBills,
  PAPER_LOW_BILLS_MAX,
  PAPER_LOW_BILLS_MIN,
  ROLL_LENGTH_MAX,
  ROLL_LENGTH_MIN,
} from "@/lib/printPaper";
import { formatDateTime } from "@/lib/datetime";
import {
  COPY_KINDS,
  MAX_COPIES,
  PAPER_AGENT_VERSION,
  PRINT_TIMEOUT_MAX,
  PRINT_TIMEOUT_MIN,
  STATION_AGENT_VERSION,
  agentPrinterOnline,
  agentPrinterStatusText,
  cleanPaperMm,
  copiesAgentWarning,
  draftTicks,
  isTicked,
  mergePrinterMapStatus,
  paperLowDraftError,
  setPrinterFeatures,
  paperFromAppLabel,
  parsePrintTimeout,
  printerMapDirty,
  printerMapDraft,
  printerConnectionLabel,
  printerDisplayName,
  printerGroups,
  printerMapPutBody,
  printerOsLabel,
  sectionTickKey,
  setPrinterBranch,
  setPrinterDrawerPin,
  setPrinterPaper,
  setPrinterPaperLow,
  setPrinterTick,
  setSupplierAllTables,
  setSupplierTable,
  setSupplierTakeaway,
  SUPPLIER_TAKEAWAY_LABEL,
  branchTables,
  kotSectionSummary,
  supplierChoices,
  supplierGaps,
  supplierPickEmpty,
  type PaperLowDraft,
  type PrinterFeaturesDraft,
  type PaperMm,
  type PrintAgent,
  type PrintCopies,
  type PrintCopiesState,
  type PrinterMap,
  type PrinterMapDraft,
  type SupplierAddonChoice,
  type SupplierCancelChoice,
  type SupplierChoices,
  type PrinterMapRow,
  type PrinterMapSettingsPut,
  type PrinterTickKey,
  type PrinterTicks,
} from "@/lib/printing";
import { useConfirmDialog } from "@/lib/ui/useConfirmDialog";
import { backupRouteOptions, selfCheckText, setupTodoCount, shopSetupChip } from "@/lib/printSetup";
import { usePolling } from "@/lib/ui/usePolling";

const MAP_POLL_MS = 15_000;
/** Shop paper for browser bills until superadmin saves one (`Tenant.receipt_paper_mm` default). */
const DEFAULT_RECEIPT_PAPER: PaperMm = 80;

function shopReceiptPaper(map: Pick<PrinterMap, "receipt_paper_mm"> | null): PaperMm {
  return cleanPaperMm(map?.receipt_paper_mm) ?? DEFAULT_RECEIPT_PAPER;
}

type Props = {
  shop: OpsShop;
  busy: boolean;
  /** Switch the shop's Printers module on (saved modules + `hardware.print`). */
  onTurnOnPrinters: () => void;
};

function errorText(err: unknown, fallback: string): string {
  return err instanceof ApiError ? err.message : fallback;
}

/** Inline "Moved from …" notes, keyed `<printer id>:<tick>` (or `<printer id>:branch`). */
type MoveNotes = Record<string, string>;

/** Drop notes whose tick is no longer on (the tick moved on again or was unticked). */
function liveNotes(notes: MoveNotes, map: PrinterMap, draft: PrinterMapDraft): MoveNotes {
  const rows = new Map(map.printers.map((p) => [p.id, p]));
  return Object.fromEntries(
    Object.entries(notes).filter(([key]) => {
      const at = key.indexOf(":");
      const row = rows.get(key.slice(0, at));
      const tick = key.slice(at + 1);
      if (!row) return false;
      return tick === "branch" || isTicked(draftTicks(draft, row), tick as PrinterTickKey);
    }),
  );
}

/**
 * Superadmin → shop → Printers: the printer map (print-jobs.md § Printer map) — a card per
 * printer with what it prints, KOT sections, slip timeout — and copies per print (§ Copies).
 * The shop owner only reads this on Admin → Printer.
 */
export function OpsShopPrinters({ shop, busy, onTurnOnPrinters }: Props) {
  const { confirm, dialog } = useConfirmDialog();
  const [map, setMap] = useState<PrinterMap | null>(null);
  const [draft, setDraft] = useState<PrinterMapDraft>({});
  const [timeoutDraft, setTimeoutDraft] = useState("");
  const [receiptPaperDraft, setReceiptPaperDraft] = useState<PaperMm>(DEFAULT_RECEIPT_PAPER);
  const [supplierDraft, setSupplierDraft] = useState<SupplierChoices>({ addon: "new_items", cancel: "small" });
  const [moveNotes, setMoveNotes] = useState<MoveNotes>({});
  const [announce, setAnnounce] = useState("");
  const [loadError, setLoadError] = useState<string | null>(null);
  const [cardError, setCardError] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [savedNote, setSavedNote] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [deleting, setDeleting] = useState<string | null>(null);
  const mapUrl = `/ops/tenants/${shop.id}/printer-map/`;
  const logs = usePrintAgentLogs(shop.id, setAnnounce);
  const fetchLogText = useLogText(shop.id);
  const [viewLog, setViewLog] = useState<LogViewTarget | null>(null);
  /** Printer trouble for the banner, refreshed with the 15 s poll (the shop row is loaded once). */
  const [summary, setSummary] = useState<OpsPrintAgentsSummary | undefined>(shop.print_agents_summary);
  const [newRollBusy, setNewRollBusy] = useState<string | null>(null);
  const shopRef = useMemo(
    () => ({ id: shop.id, slug: shop.slug, timezone: shop.timezone }),
    [shop.id, shop.slug, shop.timezone],
  );

  const timeoutValue = parsePrintTimeout(timeoutDraft);
  const timeoutChanged = !!map && timeoutDraft.trim() !== String(map.print_job_timeout_seconds);
  const receiptPaperChanged = !!map && receiptPaperDraft !== shopReceiptPaper(map);
  const savedSupplier = map ? supplierChoices(map) : null;
  const supplierChanged =
    !!savedSupplier &&
    (supplierDraft.addon !== savedSupplier.addon || supplierDraft.cancel !== savedSupplier.cancel);
  const dirty =
    !!map && (printerMapDirty(map, draft) || timeoutChanged || receiptPaperChanged || supplierChanged);

  // Polls read these through refs: while there are unsaved ticks only status fields refresh.
  const dirtyRef = useRef(false);
  useEffect(() => {
    dirtyRef.current = dirty;
  }, [dirty]);
  /** Bumped by saves / deletes so a poll that started before them cannot undo their result. */
  const generation = useRef(0);

  const applyMap = useCallback((next: PrinterMap, replace: boolean) => {
    if (!replace && dirtyRef.current) {
      setMap((prev) => (prev ? mergePrinterMapStatus(prev, next) : next));
      return;
    }
    dirtyRef.current = false;
    setMap(next);
    setDraft(printerMapDraft(next.printers));
    setTimeoutDraft(String(next.print_job_timeout_seconds));
    setReceiptPaperDraft(shopReceiptPaper(next));
    setSupplierDraft(supplierChoices(next));
    setMoveNotes({});
  }, []);

  const loadAgents = logs.loadAgents;
  const shopId = shop.id;
  const loadSummary = useCallback(async () => {
    try {
      const rows = await api<OpsShop[]>("/ops/tenants/", opsApi);
      const row = rows.find((r) => r.id === shopId);
      if (row) setSummary(row.print_agents_summary);
    } catch {
      // Keep the last banner; the map shows its own load error.
    }
  }, [shopId]);
  const load = useCallback(async () => {
    const gen = generation.current;
    void loadAgents();
    void loadSummary();
    try {
      const next = await api<PrinterMap>(mapUrl, opsApi);
      if (gen !== generation.current) return;
      applyMap(next, false);
      setLoadError(null);
    } catch (err) {
      if (gen === generation.current) setLoadError(errorText(err, "Could not load the printers"));
    }
  }, [mapUrl, applyMap, loadAgents, loadSummary]);

  usePolling(load, { intervalMs: MAP_POLL_MS });

  /** After a section or printer change: reload now, keeping unsaved ticks. */
  const reloadKeepingTicks = useCallback(async () => {
    generation.current += 1;
    await load();
  }, [load]);

  const rows = useMemo(() => map?.printers || [], [map]);
  const moduleOn = (shop.features || []).includes("hardware.print");
  const online = rows.filter((p) => p.is_online).length;
  const multiBranch = (map?.branches.length || 0) > 1;
  const nameOf = useCallback(
    (id: string) => rows.find((p) => p.id === id)?.agent_id || "",
    [rows],
  );

  function noteMove(printerId: string, key: string, movedFrom: string[], what: string) {
    setMoveNotes((notes) => {
      const next = { ...notes };
      delete next[`${printerId}:${key}`];
      if (movedFrom.length) next[`${printerId}:${key}`] = `Moved from ${movedFrom.join(", ")}`;
      return next;
    });
    if (movedFrom.length) {
      setAnnounce(`${what} moved from ${movedFrom.join(", ")} to ${nameOf(printerId)}.`);
    }
  }

  function tick(row: PrinterMapRow, key: PrinterTickKey, on: boolean, what: string) {
    if (!map) return;
    const change = setPrinterTick(map.printers, draft, row.id, key, on);
    setDraft(change.draft);
    setSavedNote(null);
    setSaveError(null);
    setMoveNotes((notes) => liveNotes(notes, map, change.draft));
    noteMove(row.id, key, change.movedFrom, what);
  }

  function changeBranch(row: PrinterMapRow, branchId: string) {
    if (!map) return;
    const change = setPrinterBranch(map.printers, draft, row.id, branchId, map.sections);
    setDraft(change.draft);
    setSavedNote(null);
    setMoveNotes((notes) => liveNotes(notes, map, change.draft));
    noteMove(row.id, "branch", change.movedFrom, "Bills / KOT");
  }

  function changePin(row: PrinterMapRow, pin: 0 | 1) {
    if (!map) return;
    setDraft(setPrinterDrawerPin(map.printers, draft, row.id, pin));
    setSavedNote(null);
  }

  function changeSupplier(next: PrinterMapDraft) {
    setDraft(next);
    setSavedNote(null);
    setSaveError(null);
  }

  function changePaper(row: PrinterMapRow, paper: PaperMm | null) {
    if (!map) return;
    setDraft(setPrinterPaper(map.printers, draft, row.id, paper));
    setSavedNote(null);
    setSaveError(null);
  }

  function changeFeatures(row: PrinterMapRow, change: Partial<PrinterFeaturesDraft>) {
    if (!map) return;
    setDraft(setPrinterFeatures(map.printers, draft, row.id, change));
    setSavedNote(null);
    setSaveError(null);
  }

  function changePaperLow(row: PrinterMapRow, change: Partial<PaperLowDraft>) {
    if (!map) return;
    setDraft(setPrinterPaperLow(map.printers, draft, row.id, change));
    setSavedNote(null);
    setSaveError(null);
  }

  async function newRoll(row: PrinterMapRow) {
    const ok = await confirm({
      title: "Fitted a new paper roll?",
      body: `${printerDisplayName(row)} starts counting paper again from a full roll.`,
      confirmLabel: "New roll fitted",
    });
    if (!ok) return;
    setNewRollBusy(row.id);
    setCardError(null);
    try {
      await api(`/ops/tenants/${shop.id}/print-agents/${row.id}/new-roll/`, { method: "POST", ...opsApi });
      setAnnounce(`New roll noted for ${printerDisplayName(row)}.`);
      await reloadKeepingTicks();
    } catch (err) {
      setCardError(
        err instanceof ApiError && err.requestId
          ? `${err.message} (Ref: ${err.requestId})`
          : errorText(err, "Could not note the new roll"),
      );
    } finally {
      setNewRollBusy(null);
    }
  }

  function undo() {
    if (!map) return;
    applyMap(map, true);
    setSaveError(null);
    setAnnounce("Changes undone.");
  }

  async function save() {
    if (!map || saving) return;
    if (timeoutValue == null) {
      setSaveError(`Slip timeout must be a whole number from ${PRINT_TIMEOUT_MIN} to ${PRINT_TIMEOUT_MAX}.`);
      return;
    }
    const emptyPick = map.printers.find((r) => supplierPickEmpty(draftTicks(draft, r)));
    if (emptyPick) {
      setSaveError(`${printerDisplayName(emptyPick)}: pick at least one table or ${SUPPLIER_TAKEAWAY_LABEL}.`);
      return;
    }
    const paperBad = paperLowDraftError(map.printers, draft);
    if (paperBad) {
      setSaveError(
        paperBad.field === "roll"
          ? `${printerDisplayName(paperBad.row)}: Roll length must be ${ROLL_LENGTH_MIN} to ${ROLL_LENGTH_MAX} m, or empty for the default.`
          : `${printerDisplayName(paperBad.row)}: Warn at must be a whole number from ${PAPER_LOW_BILLS_MIN} to ${PAPER_LOW_BILLS_MAX}.`,
      );
      return;
    }
    setSaving(true);
    setSaveError(null);
    setSavedNote(null);
    generation.current += 1;
    // No print app yet: save only the browser paper (a whole map would switch routing on).
    const settingsOnly = map.printers.length === 0;
    const body: PrinterMapSettingsPut | ReturnType<typeof printerMapPutBody> = settingsOnly
      ? { receipt_paper_mm: receiptPaperDraft }
      : printerMapPutBody(map, draft, timeoutValue, receiptPaperDraft, supplierDraft);
    try {
      const next = await api<PrinterMap>(mapUrl, { method: "PUT", ...opsApi, body });
      generation.current += 1;
      applyMap(next, true);
      setSavedNote(
        settingsOnly
          ? "Saved. Bills printed from the browser use this paper."
          : "Saved. Each printer prints what is ticked from the next slip.",
      );
    } catch (err) {
      setSaveError(errorText(err, "Could not save the printers"));
    } finally {
      setSaving(false);
    }
  }

  async function remove(row: PrinterMapRow) {
    const ok = await confirm({
      title: `Delete printer “${row.agent_id}”?`,
      body: "It goes off this list. Its printed and failed slips stay. If the print app on that computer is started again, it comes back here.",
      confirmLabel: "Delete printer",
      danger: true,
    });
    if (!ok) return;
    setDeleting(row.id);
    setCardError(null);
    try {
      await api(`/ops/tenants/${shop.id}/print-agents/${row.id}/`, { method: "DELETE", ...opsApi });
      setAnnounce(`${row.agent_id} deleted.`);
      await reloadKeepingTicks();
    } catch (err) {
      setCardError(errorText(err, "Could not delete the printer"));
    } finally {
      setDeleting(null);
    }
  }

  async function downloadLog(row: PrinterMapRow, log: OpsAgentLogRow): Promise<string | null> {
    try {
      const data = await fetchLogText(row.id, log.id);
      downloadPrintLog(printLogFileName(shop.slug, row.agent_id, data.created_at, shop.timezone), data.text);
      return null;
    } catch (err) {
      if (err instanceof ApiError) {
        return err.requestId ? `${err.message} (Ref: ${err.requestId})` : err.message;
      }
      return "Could not download the log";
    }
  }

  const setupChip = shopSetupChip(rows.map((r) => (r.setup ? setupTodoCount(r.setup) : null)));
  const locked = saving || busy;
  const canSave =
    !!map && !saving && (rows.length > 0 ? dirty || !map.managed : receiptPaperChanged);

  return (
    <>
      {dialog}
      <section className="panel" aria-labelledby="ops-printers-head">
        <div className="admin-panel-head">
          <h2 id="ops-printers-head">
            {!map
              ? "Printers"
              : `Printers · ${online} live${rows.length > online ? ` · ${rows.length - online} offline` : ""}`}
          </h2>
          <p className="muted">
            Tick what each printer prints: <strong>Bills</strong> (also credit notes and the
            day-close Z report), <strong>Cash drawer</strong> (with Bills),{" "}
            <strong>KOT</strong> (kitchen tickets), each <strong>KOT section</strong> and{" "}
            <strong>Supplier</strong> (every KOT on one slip, for the counter that sets the trays).
            Each goes to one printer{multiBranch ? " per branch" : ""}: ticking it here takes it off
            the other printer. Supplier is the exception: tick it on as many printers as you need.
            Printers are grouped by the computer they are on. The shop owner and
            the print app see this but cannot change it. Live status refreshes every 15 s.
          </p>
        </div>
        <OpsPrinterTrouble variant="banner" summary={summary} timeZone={shop.timezone} />
        {setupChip ? (
          <p className="ops-setup-chip printer-map-meta" data-all-set={setupChip.allSet}>
            {setupChip.allSet ? "✓ " : ""}
            {setupChip.text}
          </p>
        ) : null}
        {loadError ? (
          <div className="error" role="alert">
            {loadError}
          </div>
        ) : null}
        {!moduleOn && rows.length > 0 ? (
          <div className="admin-agent-warning" role="note" style={{ flexWrap: "wrap" }}>
            <AdminIcon name="warning" />
            <span style={{ flex: "1 1 16rem" }}>
              This shop prints, but its Printers module is off, so the owner has no Printer page.
            </span>
            <AdminAction
              type="button"
              className="btn btn-primary"
              icon="power"
              label="Turn on Printers"
              showLabel
              disabled={busy}
              onClick={onTurnOnPrinters}
            />
          </div>
        ) : null}
        {map && !map.managed && rows.length > 0 ? (
          <p className="admin-agent-warning" role="note">
            <AdminIcon name="warning" /> Not saved yet. Until you save, the printers keep printing
            the old way. Check the ticks below, then press Save.
          </p>
        ) : null}
        {cardError ? (
          <div className="error" role="alert">
            {cardError}
          </div>
        ) : null}
        {!map ? (
          <p className="muted">{loadError ? "Could not load the printers." : "Loading…"}</p>
        ) : rows.length === 0 ? (
          <AdminEmptyState
            icon="power"
            title="No print app connected yet"
            description="Give the shop its print token (Superadmin → Printer) and start the MeelMate print app on the counter computer. It shows up here by itself."
          />
        ) : (
          <div className="printer-map-groups">
            {printerGroups(rows).map((group) => (
              <div key={group.key || "all"} className="printer-map-group">
                {group.title ? (
                  <p className="printer-map-group-title">
                    {group.title}
                    <span className="muted">
                      {" "}
                      · {group.rows.length} printer{group.rows.length === 1 ? "" : "s"}
                    </span>
                  </p>
                ) : null}
                <ul className="printer-map-list" aria-label={group.title || "Printers"}>
                  {group.rows.map((row) => (
                    <PrinterCard
                      key={row.id}
                      row={row}
                      ticks={draftTicks(draft, row)}
                      map={map}
                      multiBranch={multiBranch}
                      disabled={locked}
                      deleting={deleting === row.id}
                      notes={moveNotes}
                      onTick={(key, on, what) => tick(row, key, on, what)}
                      onPin={(pin) => changePin(row, pin)}
                      onPaper={(paper) => changePaper(row, paper)}
                      onBranch={(branchId) => changeBranch(row, branchId)}
                      onSupplierAll={(all) =>
                        changeSupplier(setSupplierAllTables(map.printers, draft, row.id, all))
                      }
                      onSupplierTable={(tableId, on) =>
                        changeSupplier(setSupplierTable(map.printers, draft, row.id, tableId, on))
                      }
                      onSupplierTakeaway={(on) =>
                        changeSupplier(setSupplierTakeaway(map.printers, draft, row.id, on))
                      }
                      onDelete={() => void remove(row)}
                      timeZone={shop.timezone}
                      newRollBusy={newRollBusy === row.id}
                      onPaperLow={(change) => changePaperLow(row, change)}
                      onFeatures={(change) => changeFeatures(row, change)}
                      onNewRoll={() => void newRoll(row)}
                      logPanel={
                        <PrinterLogPanel
                          shop={shopRef}
                          agentPk={row.id}
                          agentId={row.agent_id}
                          info={logs.agents[row.id]}
                          askState={logs.askState(row.id)}
                          asking={logs.asking === row.id}
                          askError={logs.askError[row.id] || ""}
                          version={logs.logsVersion[row.id] || 0}
                          onAsk={() => void logs.askLog(row.id, row.agent_id)}
                          onView={(log) => setViewLog({ agentPk: row.id, agentId: row.agent_id, log })}
                          onDownload={(log) => downloadLog(row, log)}
                        />
                      }
                    />
                  ))}
                </ul>
              </div>
            ))}
            {map.branches.map((branch) => {
              const gap = supplierGaps(map, draft, branch.id);
              if (!gap) return null;
              const left = [...gap.tables, ...(gap.takeaway ? [SUPPLIER_TAKEAWAY_LABEL] : [])];
              const shown = left.length > 12 ? [...left.slice(0, 12), `${left.length - 12} more`] : left;
              return (
                <p key={branch.id} className="admin-agent-warning" role="note">
                  <AdminIcon name="warning" /> No supplier slip{multiBranch ? ` in ${branch.name}` : ""} for{" "}
                  {shown.join(", ")}. Tick them on a supplier printer, or set one to All tables.
                </p>
              );
            })}
          </div>
        )}
        {map ? (
          <>
            {rows.some((r) => draftTicks(draft, r).supplier) ||
            (savedSupplier && (savedSupplier.addon !== "new_items" || savedSupplier.cancel !== "small")) ? (
              <fieldset className="printer-map-supplier-slips">
                <legend>Supplier slips</legend>
                <div className="field printer-map-timeout">
                  <label htmlFor="ops-supplier-addon">When items are added</label>
                  <select
                    id="ops-supplier-addon"
                    value={supplierDraft.addon}
                    disabled={locked}
                    aria-describedby="ops-supplier-addon-hint"
                    onChange={(e) => {
                      setSupplierDraft((d) => ({ ...d, addon: e.target.value as SupplierAddonChoice }));
                      setSavedNote(null);
                    }}
                  >
                    <option value="new_items">New items only</option>
                    <option value="full_order">Full order again</option>
                  </select>
                  <span id="ops-supplier-addon-hint" className="muted printer-map-tick-hint">
                    {supplierDraft.addon === "full_order"
                      ? "SUPPLIER - FULL ORDER: every item of the table, the new ones marked (NEW)."
                      : "SUPPLIER - NEW ITEMS with ADD-ON: only what was just added."}
                  </span>
                </div>
                <div className="field printer-map-timeout">
                  <label htmlFor="ops-supplier-cancel">When an item is cancelled</label>
                  <select
                    id="ops-supplier-cancel"
                    value={supplierDraft.cancel}
                    disabled={locked}
                    aria-describedby="ops-supplier-cancel-hint"
                    onChange={(e) => {
                      setSupplierDraft((d) => ({ ...d, cancel: e.target.value as SupplierCancelChoice }));
                      setSavedNote(null);
                    }}
                  >
                    <option value="small">Small cancel slip</option>
                    <option value="full_order">Full order, cancelled item crossed</option>
                    <option value="none">No slip</option>
                  </select>
                  <span id="ops-supplier-cancel-hint" className="muted printer-map-tick-hint">
                    {supplierDraft.cancel === "full_order"
                      ? "SUPPLIER - FULL ORDER: what is left on the table, the cancelled item crossed out."
                      : supplierDraft.cancel === "none"
                        ? "Only the kitchens get the cancel slip. Tell the supplier what was cancelled."
                        : "CANCEL KOT with only the cancelled item, like the kitchen gets."}
                  </span>
                </div>
              </fieldset>
            ) : null}
            {rows.length > 0 ? (
              <div className="field printer-map-timeout">
                <label htmlFor="ops-print-timeout">Slip timeout (seconds)</label>
                <input
                  id="ops-print-timeout"
                  type="number"
                  inputMode="numeric"
                  min={PRINT_TIMEOUT_MIN}
                  max={PRINT_TIMEOUT_MAX}
                  step={1}
                  value={timeoutDraft}
                  disabled={locked}
                  aria-describedby="ops-print-timeout-hint"
                  aria-invalid={timeoutValue == null}
                  onChange={(e) => {
                    setTimeoutDraft(e.target.value);
                    setSavedNote(null);
                  }}
                />
                <span id="ops-print-timeout-hint" className="muted printer-map-tick-hint">
                  {timeoutValue == null
                    ? `Enter a whole number from ${PRINT_TIMEOUT_MIN} to ${PRINT_TIMEOUT_MAX}.`
                    : "If no printer picks a slip up in this time, it goes to Failed slips and does not print later by surprise. Usually 15."}
                </span>
              </div>
            ) : null}
            <div className="field printer-map-timeout printer-map-receipt-paper">
              <label htmlFor="ops-receipt-paper">Paper for bills printed from the browser</label>
              <select
                id="ops-receipt-paper"
                value={String(receiptPaperDraft)}
                disabled={locked}
                aria-describedby="ops-receipt-paper-hint"
                onChange={(e) => {
                  setReceiptPaperDraft(Number(e.target.value) === 58 ? 58 : 80);
                  setSavedNote(null);
                  setSaveError(null);
                }}
              >
                <option value="58">58 mm</option>
                <option value="80">80 mm</option>
              </select>
              <span id="ops-receipt-paper-hint" className="muted printer-map-tick-hint">
                {rows.length > 0
                  ? "When no print app holds Bills, or its paper is not known. A paper set on the Bills printer above wins."
                  : "No print app here, so every bill printed from the browser uses this."}
              </span>
            </div>
            {saveError ? (
              <div className="error" role="alert">
                {saveError}
              </div>
            ) : null}
            <div className="printer-map-footer">
              {dirty ? <strong className="printer-map-dirty">Unsaved changes</strong> : null}
              {dirty ? (
                <AdminAction
                  type="button"
                  className="btn btn-ghost"
                  icon="refresh"
                  label="Undo changes"
                  showLabel
                  disabled={saving}
                  onClick={undo}
                />
              ) : null}
              <AdminAction
                type="button"
                className="btn btn-primary"
                icon="save"
                label={saving ? "Saving…" : "Save"}
                showLabel
                disabled={!canSave || timeoutValue == null}
                onClick={() => void save()}
              />
            </div>
            {savedNote ? (
              <p className="muted" style={{ marginTop: "0.5rem", textAlign: "right" }}>
                {savedNote}
              </p>
            ) : null}
          </>
        ) : null}
        <p className="printer-map-sr" role="status" aria-live="polite">
          {savedNote || announce}
        </p>
      </section>
      <PrintLogViewer
        shop={shopRef}
        target={viewLog}
        fetchText={fetchLogText}
        onClose={() => setViewLog(null)}
      />
      {map ? <OpsKotSections shopId={shop.id} map={map} onChanged={reloadKeepingTicks} /> : null}
      <OpsPrintCopies shopId={shop.id} agents={rows} />
      <OpsBillPrinting shopId={shop.id} />
      <OpsBillLook shopId={shop.id} />
      <OpsBillLogo shopId={shop.id} />
      {rows.length > 0 ? <PaperUseReport shopId={shop.id} /> : null}
    </>
  );
}

type CardProps = {
  row: PrinterMapRow;
  ticks: PrinterTicks;
  map: PrinterMap;
  multiBranch: boolean;
  disabled: boolean;
  deleting: boolean;
  notes: MoveNotes;
  onTick: (key: PrinterTickKey, on: boolean, what: string) => void;
  onPin: (pin: 0 | 1) => void;
  onPaper: (paper: PaperMm | null) => void;
  onBranch: (branchId: string) => void;
  onSupplierAll: (all: boolean) => void;
  onSupplierTable: (tableId: string, on: boolean) => void;
  onSupplierTakeaway: (on: boolean) => void;
  onDelete: () => void;
  /** Get log + Logs list (print-jobs.md § Print app log). */
  logPanel?: ReactNode;
  timeZone?: string;
  newRollBusy?: boolean;
  onPaperLow?: (change: Partial<PaperLowDraft>) => void;
  onNewRoll?: () => void;
  onFeatures?: (change: Partial<PrinterFeaturesDraft>) => void;
};

function PrinterCard({
  row,
  ticks,
  map,
  multiBranch,
  disabled,
  deleting,
  notes,
  onTick,
  onPin,
  onPaper,
  onBranch,
  onSupplierAll,
  onSupplierTable,
  onSupplierTakeaway,
  onDelete,
  logPanel,
  timeZone,
  newRollBusy = false,
  onPaperLow,
  onNewRoll,
  onFeatures,
}: CardProps) {
  const id = `pm-${row.id}`;
  const sections = map.sections.filter((s) => s.branch_id === ticks.branch_id);
  const printerOk = agentPrinterOnline(row);
  const seen = row.last_seen || row.last_poll_at;
  const locked = disabled || !row.supports_routing;
  const sectionIds = new Set(sections.map((s) => s.id));
  const printsNothing =
    !ticks.bills &&
    !ticks.kot &&
    !ticks.supplier &&
    !ticks.section_ids.some((s) => sectionIds.has(s));
  const name = printerDisplayName(row);
  const printerName = typeof row.meta?.printer_name === "string" ? row.meta.printer_name.trim() : "";
  const connection = [
    printerConnectionLabel(row.transport),
    printerName && printerName !== name ? printerName : "",
  ].filter(Boolean).join(" · ");
  const tone = !row.is_online ? "off" : printerOk ? "live" : "warn";
  const note = (key: string) => notes[`${row.id}:${key}`];
  const moved = [
    ["Bills", note("bills")],
    ["KOT", note("kot")],
    ...sections.map((sec) => [`KOT: ${sec.name}`, note(sectionTickKey(sec.id))]),
  ]
    .filter(([, text]) => text)
    .map(([what, text]) => `${what}: ${text}`);
  const paperUnsaved = (ticks.paper_mm ?? null) !== (row.paper_mm ?? null);
  const browserBills = ticks.bills && ticks.paper_mm != null;
  // Any app version can be set: an older app keeps its own paper until it is updated, but
  // bills printed from the browser follow this printer's paper right away (§ Paper width).
  const paperHint =
    (!row.supports_paper
      ? `This print app${row.agent_version ? ` (${row.agent_version})` : ""} keeps its own paper setting until it's updated to ${PAPER_AGENT_VERSION}.` +
        (browserBills ? " Bills printed from the browser use this now." : "")
      : ticks.paper_mm == null
        ? "Uses the paper set in the print app on that computer."
        : `Prints on ${ticks.paper_mm} mm paper.${ticks.bills ? " Bills printed from the browser use it too." : ""}`) +
    (paperUnsaved ? " Starts from the next slip after you save." : "");

  return (
    <li className="printer-map-card" aria-labelledby={`${id}-name`}>
      <div className="printer-map-card-head">
        <h3 id={`${id}-name`} className="printer-map-name">
          <span className="printer-map-dot" data-live={row.is_online} data-tone={tone} aria-hidden="true">
            {row.is_online ? "●" : "○"}
          </span>
          {name}
          {name !== row.agent_id ? <span className="printer-map-agent">{row.agent_id}</span> : null}
        </h3>
        <span className="printer-map-card-side">
          <span className="admin-status" data-status={row.is_online ? undefined : "off"}>
            {row.is_online ? "Live" : "Offline"}
          </span>
          {row.is_online ? null : (
            <AdminAction
              type="button"
              className="btn btn-ghost"
              icon="trash"
              label={deleting ? `Deleting ${row.agent_id}…` : `Delete ${row.agent_id}`}
              disabled={disabled || deleting}
              onClick={onDelete}
            />
          )}
        </span>
      </div>
      <PrinterSetupChecklist id={id} setup={row.setup} />
      {connection ? <span className="muted printer-map-meta">{connection}</span> : null}
      {row.is_online && (row.printer_warning || "").trim() ? (
        <span className="admin-agent-printer-warn printer-map-meta">
          <AdminIcon name="warning" /> {row.printer_warning}
        </span>
      ) : null}
      {row.is_online && !printerOk ? (
        <span className="admin-agent-printer-warn printer-map-meta">
          <AdminIcon name="warning" /> {agentPrinterStatusText(row)}
        </span>
      ) : null}
      <span className="muted printer-map-meta">
        Last seen {seen ? formatDateTime(seen, "never") : "never"}
        {row.os_name ? ` · ${printerOsLabel(row.os_name)}` : ""}
        {row.agent_version ? ` · v${row.agent_version}` : ""}
      </span>
      {row.mode === "default" ? (
        <p className="printer-map-note">Not set up yet: the ticks below start when you press Save.</p>
      ) : null}
      {!row.supports_routing ? (
        <p className="admin-agent-warning" role="note">
          <AdminIcon name="warning" /> Update this print app to {STATION_AGENT_VERSION} or newer to
          choose what it prints.
        </p>
      ) : null}
      {multiBranch ? (
        <div className="field printer-map-branch">
          <label htmlFor={`${id}-branch`}>Branch</label>
          <select
            id={`${id}-branch`}
            value={ticks.branch_id}
            disabled={locked}
            aria-describedby={note("branch") ? `${id}-branch-note` : undefined}
            onChange={(e) => onBranch(e.target.value)}
          >
            {map.branches.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}
              </option>
            ))}
          </select>
          {note("branch") ? (
            <span id={`${id}-branch-note`} className="printer-map-tick-note">
              {note("branch")}
            </span>
          ) : null}
        </div>
      ) : null}
      <fieldset className="printer-map-ticks printer-map-chip-set">
        <legend className="printer-map-chip-legend">
          Prints<span className="printer-map-sr"> on {name}</span>
        </legend>
        <div className="printer-map-chip-row">
          <PrinterTickBox
            variant="chip"
            id={`${id}-bills`}
            title="Bills"
            hint="Also credit notes and the day-close Z report."
            note={note("bills")}
            checked={ticks.bills}
            disabled={locked}
            onChange={(on) => onTick("bills", on, "Bills")}
          />
          <PrinterTickBox
            variant="chip"
            id={`${id}-drawer`}
            title="Cash drawer"
            hint={
              ticks.bills
                ? "Opens the cash drawer plugged into this printer on cash payments."
                : "Tick Bills first: the drawer opens from the bills printer."
            }
            checked={ticks.bills && ticks.cash_drawer}
            disabled={locked || !ticks.bills}
            onChange={(on) => onTick("cash_drawer", on, "Cash drawer")}
          />
          <PrinterTickBox
            variant="chip"
            id={`${id}-kot`}
            title="KOT"
            hint={
              sections.length
                ? "Kitchen tickets for all items not in a KOT section."
                : "Kitchen tickets for every item. Also add-ons, cancellations and table moves."
            }
            note={note("kot")}
            checked={ticks.kot}
            disabled={locked}
            onChange={(on) => onTick("kot", on, "KOT")}
          />
          {sections.map((s) => {
            const key = sectionTickKey(s.id);
            const cats = kotSectionSummary(s, map.categories, map.items);
            return (
              <PrinterTickBox
                variant="chip"
                key={s.id}
                id={`${id}-section-${s.id}`}
                title={`KOT: ${s.name}`}
                hint={cats ? `Only ${cats}.` : "Nothing in it yet: add categories or items under KOT sections below."}
                note={note(key)}
                checked={ticks.section_ids.includes(s.id)}
                disabled={locked}
                onChange={(on) => onTick(key, on, `KOT: ${s.name}`)}
              />
            );
          })}
          <PrinterTickBox
            variant="chip"
            id={`${id}-supplier`}
            title="Supplier"
            hint="A copy of every KOT with all its items on one slip, so the supplier counter can set each tray. Also add-ons, cancellations and table moves. More than one printer can have it."
            checked={ticks.supplier}
            disabled={locked}
            onChange={(on) => onTick("supplier", on, "Supplier")}
          />
        </div>
        {moved.length ? (
          // Screen readers hear these as each chip's description; this line is for the eye.
          <p className="printer-map-tick-note printer-map-moved" aria-hidden="true">
            {moved.join(" · ")}
          </p>
        ) : null}
        {ticks.supplier ? (
          <div className="printer-map-supplier">
            <div className="printer-map-subfield">
              <label htmlFor={`${id}-supplier-tables`}>Supplier tables</label>
              <select
                id={`${id}-supplier-tables`}
                value={ticks.supplier_tables === null ? "all" : "pick"}
                disabled={locked}
                onChange={(e) => onSupplierAll(e.target.value === "all")}
              >
                <option value="all">All tables</option>
                <option value="pick">Pick tables</option>
              </select>
            </div>
            {ticks.supplier_tables !== null ? (
              <div className="printer-map-chip-row" role="group" aria-label={`Supplier tables on ${name}`}>
                {branchTables(map.tables ?? [], ticks.branch_id).map((t) => (
                  <PrinterTickBox
                    variant="chip"
                    key={t.id}
                    id={`${id}-supplier-${t.id}`}
                    title={t.name}
                    checked={(ticks.supplier_tables ?? []).includes(t.id)}
                    disabled={locked}
                    onChange={(on) => onSupplierTable(t.id, on)}
                  />
                ))}
                <PrinterTickBox
                  variant="chip"
                  id={`${id}-supplier-takeaway`}
                  title={SUPPLIER_TAKEAWAY_LABEL}
                  hint="Orders with no table: takeaway, token and Counter bills."
                  checked={ticks.supplier_takeaway}
                  disabled={locked}
                  onChange={onSupplierTakeaway}
                />
              </div>
            ) : null}
            {supplierPickEmpty(ticks) ? (
              <p className="printer-map-tick-note" role="alert">
                Pick at least one table or {SUPPLIER_TAKEAWAY_LABEL}.
              </p>
            ) : null}
          </div>
        ) : null}
        {ticks.bills && ticks.cash_drawer ? (
          <div className="printer-map-subfield">
            <label htmlFor={`${id}-pin`}>Drawer pin</label>
            <select
              id={`${id}-pin`}
              value={ticks.drawer_pin}
              disabled={locked}
              onChange={(e) => onPin(Number(e.target.value) === 1 ? 1 : 0)}
            >
              <option value={0}>Pin 2 (most drawers)</option>
              <option value={1}>Pin 5</option>
            </select>
          </div>
        ) : null}
      </fieldset>
      <div className="field printer-map-branch printer-map-paper">
        <label htmlFor={`${id}-paper`}>Paper</label>
        <select
          id={`${id}-paper`}
          value={ticks.paper_mm == null ? "" : String(ticks.paper_mm)}
          disabled={disabled}
          aria-describedby={`${id}-paper-hint`}
          onChange={(e) => {
            const v = Number(e.target.value);
            onPaper(v === 58 || v === 80 ? v : null);
          }}
        >
          <option value="">{paperFromAppLabel(row.reported_paper_mm)}</option>
          <option value="58">58 mm</option>
          <option value="80">80 mm</option>
        </select>
        <span id={`${id}-paper-hint`} className="muted printer-map-tick-hint">
          {paperHint}
        </span>
      </div>
      {onPaperLow && row.paper_low_enabled !== undefined ? (
        <PaperBlock
          id={id}
          name={name}
          row={row}
          ticks={ticks}
          disabled={disabled}
          timeZone={timeZone}
          newRollBusy={newRollBusy}
          onChange={onPaperLow}
          onNewRoll={onNewRoll}
        />
      ) : null}
      {row.capabilities !== undefined ? <PrinterCheckBlock id={id} row={row} timeZone={timeZone} /> : null}
      {onFeatures && row.backup_route_enabled !== undefined ? (
        <FeaturesBlock
          id={id}
          name={name}
          row={row}
          ticks={ticks}
          others={map.printers.filter((p) => p.id !== row.id)}
          disabled={disabled}
          timeZone={timeZone}
          onChange={onFeatures}
        />
      ) : null}
      {printsNothing ? (
        <p className="muted printer-map-meta">
          {row.mode === "nothing"
            ? "Nothing ticked: this printer prints nothing."
            : "Nothing ticked: after you save, this printer prints nothing."}
        </p>
      ) : null}
      {logPanel}
    </li>
  );
}

/** Printer card → Paper: paper low switch, roll length, warn at, live line, New roll fitted. */
function PaperBlock({
  id,
  name,
  row,
  ticks,
  disabled,
  timeZone,
  newRollBusy,
  onChange,
  onNewRoll,
}: {
  id: string;
  name: string;
  row: PrinterMapRow;
  ticks: PrinterTicks;
  disabled: boolean;
  timeZone?: string;
  newRollBusy: boolean;
  onChange: (change: Partial<PaperLowDraft>) => void;
  onNewRoll?: () => void;
}) {
  const paperMm = ticks.paper_mm ?? row.reported_paper_mm ?? row.capabilities?.paper_mm ?? null;
  const rollBad = parseRollLength(ticks.roll_length_text) === "invalid";
  const warnBad = parseWarnBills(ticks.warn_bills_text) === "invalid";
  const live = paperLine(row.paper, timeZone);
  const on = ticks.paper_low_enabled;
  return (
    <fieldset className="printer-paper">
      <legend className="printer-map-chip-legend">
        Paper<span className="printer-map-sr"> on {name}</span>
      </legend>
      <PrinterTickBox
        id={`${id}-paper-low`}
        title="Paper low warning"
        hint="Warns on the POS and the print app before the roll runs out."
        checked={on}
        disabled={disabled}
        onChange={(checked) => onChange({ paper_low_enabled: checked })}
      />
      <div className="printer-paper-fields">
        <div className="field printer-paper-field">
          <label htmlFor={`${id}-roll`}>Roll length (m)</label>
          <input
            id={`${id}-roll`}
            type="text"
            inputMode="decimal"
            placeholder={String(defaultRollLengthM(paperMm))}
            value={ticks.roll_length_text}
            disabled={disabled || !on}
            aria-invalid={rollBad}
            aria-describedby={`${id}-roll-hint`}
            onChange={(e) => onChange({ roll_length_text: e.target.value })}
          />
          <span id={`${id}-roll-hint`} className="muted printer-map-tick-hint">
            {rollBad
              ? `${ROLL_LENGTH_MIN} to ${ROLL_LENGTH_MAX} m, or empty.`
              : `Empty = ${defaultRollLengthM(paperMm)} m for ${paperMm === 58 ? 58 : 80} mm paper.`}
          </span>
        </div>
        <div className="field printer-paper-field">
          <label htmlFor={`${id}-warn`}>Warn at (bills)</label>
          <input
            id={`${id}-warn`}
            type="text"
            inputMode="numeric"
            placeholder="5"
            value={ticks.warn_bills_text}
            disabled={disabled || !on}
            aria-invalid={warnBad}
            aria-describedby={`${id}-warn-hint`}
            onChange={(e) => onChange({ warn_bills_text: e.target.value })}
          />
          <span id={`${id}-warn-hint`} className="muted printer-map-tick-hint">
            {warnBad
              ? `A whole number from ${PAPER_LOW_BILLS_MIN} to ${PAPER_LOW_BILLS_MAX}.`
              : "Warn when this many bills or fewer are left."}
          </span>
        </div>
      </div>
      <div className="printer-paper-live">
        <span
          className={
            live?.tone === "out"
              ? "ops-printer-trouble printer-map-meta"
              : live?.tone === "warn"
                ? "admin-agent-printer-warn printer-map-meta"
                : "muted printer-map-meta"
          }
        >
          {live && live.tone !== "ok" ? <AdminIcon name="warning" /> : null}{" "}
          {live ? live.text : row.paper_low_enabled === false ? "Paper low warning is off." : "No paper count yet."}
        </span>
        {onNewRoll ? (
          <AdminAction
            type="button"
            className="btn btn-ghost"
            icon="refresh"
            showLabel
            label={newRollBusy ? "Saving…" : "New roll fitted"}
            disabled={newRollBusy}
            onClick={onNewRoll}
          />
        ) : null}
      </div>
    </fieldset>
  );
}

/** Printer card → Features (1.2.7): WiFi backup, backup printer, morning check, KOT buzzer, tray reprint. */
function FeaturesBlock({
  id,
  name,
  row,
  ticks,
  others,
  disabled,
  timeZone,
  onChange,
}: {
  id: string;
  name: string;
  row: PrinterMapRow;
  ticks: PrinterTicks;
  others: PrinterMapRow[];
  disabled: boolean;
  timeZone?: string;
  onChange: (change: Partial<PrinterFeaturesDraft>) => void;
}) {
  const routes = backupRouteOptions(row.capabilities?.connections, row.backup_route);
  const noRoute = routes.length === 0;
  const printsKot = ticks.kot || ticks.section_ids.length > 0 || ticks.supplier;
  const check = selfCheckText(row.self_check, timeZone);
  const backupGone = !!ticks.backup_printer_id && !others.some((p) => p.id === ticks.backup_printer_id);
  return (
    <fieldset className="printer-paper printer-features">
      <legend className="printer-map-chip-legend">
        Features<span className="printer-map-sr"> of {name}</span>
      </legend>
      <PrinterTickBox
        id={`${id}-wifi-backup`}
        title="WiFi backup"
        hint={
          noRoute
            ? "No WiFi/LAN route found — run Check printer."
            : "If USB fails before printing starts, the same slip goes over WiFi."
        }
        checked={ticks.backup_route_enabled && !noRoute}
        disabled={disabled || noRoute}
        onChange={(on) =>
          onChange({
            backup_route_enabled: on,
            ...(on && !ticks.backup_route_key && routes[0] ? { backup_route_key: routes[0].key } : {}),
          })
        }
      />
      {ticks.backup_route_enabled && !noRoute ? (
        <div className="printer-map-subfield">
          <label htmlFor={`${id}-wifi-route`}>Route</label>
          <select
            id={`${id}-wifi-route`}
            value={ticks.backup_route_key}
            disabled={disabled}
            onChange={(e) => onChange({ backup_route_key: e.target.value })}
          >
            {!ticks.backup_route_key ? <option value="">Pick a route</option> : null}
            {routes.map((r) => (
              <option key={r.key} value={r.key}>
                {r.label}
              </option>
            ))}
          </select>
        </div>
      ) : null}
      <div className="printer-map-subfield printer-features-backup">
        <label htmlFor={`${id}-backup-printer`}>Backup printer</label>
        <select
          id={`${id}-backup-printer`}
          value={ticks.backup_printer_id}
          disabled={disabled || (others.length === 0 && !ticks.backup_printer_id)}
          aria-describedby={`${id}-backup-printer-hint`}
          onChange={(e) => onChange({ backup_printer_id: e.target.value })}
        >
          <option value="">None</option>
          {others.map((p) => (
            <option key={p.id} value={p.id}>
              {printerDisplayName(p)}
            </option>
          ))}
          {backupGone ? <option value={ticks.backup_printer_id}>Deleted printer</option> : null}
        </select>
        <span id={`${id}-backup-printer-hint`} className="muted printer-map-tick-hint">
          {others.length === 0
            ? "Only one printer in this shop."
            : "When a bill fails here, one copy prints there (if its app is running)."}
        </span>
      </div>
      <PrinterTickBox
        id={`${id}-self-check`}
        title="Morning self-check"
        hint="Checks paper, cover and routes after 5 am each day. Uses no paper."
        checked={ticks.self_check_enabled}
        disabled={disabled}
        onChange={(on) => onChange({ self_check_enabled: on })}
      />
      {check ? (
        <span
          className={
            check.tone === "warn" ? "admin-agent-printer-warn printer-map-meta" : "muted printer-map-meta"
          }
        >
          {check.tone === "warn" ? <AdminIcon name="warning" /> : null} Last check: {check.text}
        </span>
      ) : null}
      {printsKot ? (
        <PrinterTickBox
          id={`${id}-buzzer`}
          title="KOT buzzer"
          hint="Beeps 3 times after each KOT, if the printer has a buzzer."
          checked={ticks.kot_buzzer}
          disabled={disabled}
          onChange={(on) => onChange({ kot_buzzer: on })}
        />
      ) : null}
      <PrinterTickBox
        id={`${id}-reprint-last`}
        title="Reprint last bill from tray"
        hint="Print app menu: Reprint last bill (marked REPRINT, shown in Activity)."
        checked={ticks.reprint_last_enabled}
        disabled={disabled}
        onChange={(on) => onChange({ reprint_last_enabled: on })}
      />
    </fieldset>
  );
}

/** Printer card → Printer check: what "Check printer" in the print app found, in plain words. */
function PrinterCheckBlock({ id, row, timeZone }: { id: string; row: PrinterMapRow; timeZone?: string }) {
  const caps = row.capabilities;
  return (
    <div className="printer-check" role="group" aria-labelledby={`${id}-check`}>
      <p id={`${id}-check`} className="printer-map-chip-legend printer-check-title">
        Printer check
        {caps?.checked_at ? (
          <span className="muted">
            {" "}
            · {formatDateTime(caps.checked_at, "", timeZone ? { timeZone } : undefined)}
          </span>
        ) : null}
      </p>
      <ul className="printer-check-list">
        {capabilityLines(caps).map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>
    </div>
  );
}

function OpsPrintCopies({
  shopId,
  agents,
}: {
  shopId: string;
  agents: Pick<PrintAgent, "agent_id" | "agent_version" | "is_online">[];
}) {
  const [saved, setSaved] = useState<PrintCopiesState | null>(null);
  const [draft, setDraft] = useState<PrintCopies | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    api<PrintCopiesState>(`/ops/tenants/${shopId}/print-copies/`, opsApi)
      .then((data) => {
        if (cancelled) return;
        setSaved(data);
        setDraft(data.copies);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof ApiError ? err.message : "Could not load copies");
      });
    return () => {
      cancelled = true;
    };
  }, [shopId]);

  async function save() {
    if (!draft) return;
    setSaving(true);
    setError(null);
    setNote(null);
    try {
      const data = await api<PrintCopiesState>(`/ops/tenants/${shopId}/print-copies/`, {
        method: "PATCH",
        ...opsApi,
        body: draft,
      });
      setSaved(data);
      setDraft(data.copies);
      setNote("Saved. New slips print with these copies.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save copies");
    } finally {
      setSaving(false);
    }
  }

  const dirty =
    !!draft && !!saved && COPY_KINDS.some((k) => draft[k.key] !== saved.copies[k.key]);
  const warning = copiesAgentWarning(agents, draft);

  return (
    <section className="panel" style={{ marginTop: "1rem" }} aria-labelledby="ops-copies-head">
      <div className="admin-panel-head">
        <h2 id="ops-copies-head">Copies per print</h2>
        <AdminAction
          type="button"
          className="btn btn-primary"
          icon="save"
          label={saving ? "Saving…" : "Save copies"}
          showLabel
          disabled={saving || !draft || (!dirty && !!saved?.custom)}
          onClick={() => void save()}
        />
        <p className="muted">
          How many slips each print makes. The shop owner sees these on Admin → Printer but
          cannot change them.
          {saved && !saved.custom
            ? " Not set yet: until you save, KOT copies come from each print app’s own setting."
            : ""}
        </p>
      </div>
      {error ? <div className="error">{error}</div> : null}
      {warning ? (
        <p className="admin-agent-warning" role="note">
          <AdminIcon name="warning" /> {warning}
        </p>
      ) : null}
      {!draft ? (
        <p className="muted">Loading…</p>
      ) : (
        <ul className="lines">
          {COPY_KINDS.map((k) => (
            <li key={k.key} style={{ flexWrap: "wrap", gap: "0.75rem" }}>
              <label
                htmlFor={`ops-copies-${k.key}`}
                style={{ display: "flex", flexDirection: "column", flex: "1 1 14rem" }}
              >
                <strong>{k.label}</strong>
                {k.hint ? (
                  <span className="muted" style={{ fontSize: "0.85rem" }}>
                    {k.hint}
                  </span>
                ) : null}
              </label>
              <select
                id={`ops-copies-${k.key}`}
                value={draft[k.key]}
                disabled={saving}
                onChange={(e) => setDraft({ ...draft, [k.key]: Number(e.target.value) })}
              >
                {Array.from({ length: MAX_COPIES }, (_, i) => i + 1).map((n) => (
                  <option key={n} value={n}>
                    {n} {n === 1 ? "copy" : "copies"}
                  </option>
                ))}
              </select>
            </li>
          ))}
        </ul>
      )}
      {note ? (
        <p className="muted" role="status" style={{ marginTop: "0.75rem" }}>
          {note}
        </p>
      ) : null}
    </section>
  );
}
