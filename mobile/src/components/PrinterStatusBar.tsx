import { useCallback, useState } from "react";
import { View, Text, StyleSheet } from "react-native";
import { colors, space } from "../theme";
import { api, unwrapList } from "../lib/api";
import { useFocusPoll } from "../lib/useFocusPoll";

type PrinterRow = {
  id: string;
  name: string;
  purpose: string;
  is_active: boolean;
  online: boolean | null;
};

type StaffSettings = {
  staff_can_print_bill?: boolean;
  kot_printer?: string | null;
  bill_printer?: string | null;
  staff_bill_printer?: string | null;
};

/**
 * Floor staff printer strip.
 * Always kitchen / KOT. Cashier / staff-bill only when staff_can_print_bill is on.
 */
export function PrinterStatusBar() {
  const [printers, setPrinters] = useState<PrinterRow[]>([]);

  const load = useCallback(async () => {
    try {
      const [printerData, settings] = await Promise.all([
        api("/printers/"),
        api<StaffSettings>("/settings").catch(() => ({})),
      ]);
      const canBill = Boolean(settings.staff_can_print_bill);
      const kotId = settings.kot_printer || null;
      const billId = settings.bill_printer || null;
      const staffBillId = settings.staff_bill_printer || null;

      setPrinters(
        unwrapList<PrinterRow>(printerData as any).filter((p) => {
          if (!p.is_active) return false;
          const purpose = (p.purpose || "ANY").toUpperCase();
          const isKitchen =
            purpose === "KITCHEN" || (kotId != null && p.id === kotId);
          const isBill =
            purpose === "CASHIER" ||
            (billId != null && p.id === billId) ||
            (staffBillId != null && p.id === staffBillId);

          if (isKitchen) return true;
          if (canBill && isBill) return true;
          return false;
        }),
      );
    } catch {
      setPrinters([]);
    }
  }, []);

  useFocusPoll(load, 15000);

  if (printers.length === 0) return null;

  return (
    <View style={styles.bar} accessibilityRole="summary">
      {printers.map((p) => {
        const online = p.online === true;
        const unknown = p.online == null;
        return (
          <View key={p.id} style={styles.chip}>
            <View
              style={[
                styles.dot,
                online && styles.dotOn,
                !online && !unknown && styles.dotOff,
                unknown && styles.dotUnknown,
              ]}
            />
            <Text style={styles.name} numberOfLines={1}>
              {p.name}
            </Text>
            <Text
              style={[
                styles.status,
                online && styles.statusOn,
                !online && !unknown && styles.statusOff,
              ]}
            >
              {online ? "Online" : unknown ? "—" : "Offline"}
            </Text>
          </View>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  bar: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: space.sm,
    paddingHorizontal: space.margin,
    paddingVertical: space.sm,
    borderBottomWidth: StyleSheet.hairlineWidth,
    borderBottomColor: colors.outlineVariant,
  },
  chip: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
    paddingHorizontal: 10,
    paddingVertical: 6,
    borderRadius: 999,
    backgroundColor: colors.surfaceLow,
    borderWidth: 1,
    borderColor: colors.outlineVariant,
    maxWidth: "100%",
  },
  dot: {
    width: 8,
    height: 8,
    borderRadius: 4,
    backgroundColor: colors.onSurfaceVariant,
  },
  dotOn: { backgroundColor: "#3d9a5f" },
  dotOff: { backgroundColor: colors.error },
  dotUnknown: { backgroundColor: colors.onSurfaceVariant },
  name: {
    color: colors.onSurface,
    fontSize: 12,
    fontWeight: "650",
    maxWidth: 120,
  },
  status: {
    color: colors.onSurfaceVariant,
    fontSize: 11,
    fontWeight: "600",
  },
  statusOn: { color: "#3d9a5f" },
  statusOff: { color: colors.error },
});
