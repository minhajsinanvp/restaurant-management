import { Modal, View, Text, Pressable, StyleSheet } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { MaterialDesignIcons } from "@react-native-vector-icons/material-design-icons";
import { colors, space } from "../theme";
import { formatTime12h } from "../lib/time";

/** Short kitchen-friendly order number from UUID. */
export function orderDisplayNo(id: string): string {
  const hex = id.replace(/-/g, "").slice(-5);
  const n = Number.parseInt(hex, 16);
  if (Number.isNaN(n)) return id.slice(0, 4).toUpperCase();
  return String(n % 10000).padStart(4, "0");
}

export type OrderSentInfo = {
  id: string;
  tableName: string;
  placedAt?: string | null;
  itemCount: number;
};

type Props = {
  visible: boolean;
  order: OrderSentInfo | null;
  onBackToTables: () => void;
  onAddMore: () => void;
};

/** Full-screen “Order sent” confirmation (Stitch design). */
export function OrderSentSheet({ visible, order, onBackToTables, onAddMore }: Props) {
  const insets = useSafeAreaInsets();
  const table = order?.tableName || "Table";

  return (
    <Modal
      visible={visible}
      animationType="fade"
      presentationStyle="fullScreen"
      onRequestClose={onBackToTables}
      statusBarTranslucent
    >
      <View
        style={[
          styles.root,
          {
            paddingTop: insets.top + space.xxl,
            paddingBottom: Math.max(insets.bottom, space.lg) + space.md,
          },
        ]}
      >
        <View style={styles.center}>
          <View style={styles.iconRing}>
            <View style={styles.iconInner}>
              <MaterialDesignIcons name="check" size={36} color={colors.onPrimaryContainer} />
            </View>
          </View>

          <Text style={styles.title}>Order sent</Text>
          <Text style={styles.sub}>Kitchen ticket printed · {table}</Text>

          <View style={styles.card}>
            <View style={styles.row}>
              <Text style={styles.label}>Order #</Text>
              <Text style={styles.value}>{order ? orderDisplayNo(order.id) : "—"}</Text>
            </View>
            <View style={styles.divider} />
            <View style={styles.row}>
              <Text style={styles.label}>Time</Text>
              <Text style={styles.value}>{formatTime12h(order?.placedAt)}</Text>
            </View>
            <View style={styles.divider} />
            <View style={styles.row}>
              <Text style={styles.label}>Items</Text>
              <Text style={styles.value}>{order?.itemCount ?? 0}</Text>
            </View>
          </View>
        </View>

        <View style={styles.actions}>
          <Pressable style={styles.primaryBtn} onPress={onBackToTables}>
            <Text style={styles.primaryText}>Back to Tables</Text>
          </Pressable>
          <Pressable style={styles.secondaryBtn} onPress={onAddMore}>
            <Text style={styles.secondaryText}>Add more to {table}</Text>
          </Pressable>
        </View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  root: {
    flex: 1,
    backgroundColor: colors.bg,
    paddingHorizontal: space.margin,
    justifyContent: "space-between",
  },
  center: {
    flex: 1,
    alignItems: "center",
    justifyContent: "center",
  },
  iconRing: {
    width: 100,
    height: 100,
    borderRadius: 50,
    borderWidth: 2,
    borderColor: colors.primaryContainer,
    alignItems: "center",
    justifyContent: "center",
    marginBottom: space.xl,
  },
  iconInner: {
    width: 68,
    height: 68,
    borderRadius: 34,
    backgroundColor: colors.primaryContainer,
    alignItems: "center",
    justifyContent: "center",
  },
  title: {
    color: colors.onSurface,
    fontSize: 30,
    fontWeight: "800",
    textAlign: "center",
  },
  sub: {
    color: colors.onSurfaceVariant,
    fontSize: 14,
    textAlign: "center",
    marginTop: space.sm,
    marginBottom: space.xl,
  },
  card: {
    alignSelf: "stretch",
    backgroundColor: colors.surfaceLow,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: colors.outlineVariant,
    paddingHorizontal: space.lg,
  },
  row: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    paddingVertical: 18,
  },
  divider: {
    height: StyleSheet.hairlineWidth,
    backgroundColor: colors.outlineVariant,
  },
  label: { color: colors.onSurfaceVariant, fontSize: 15 },
  value: { color: colors.onSurface, fontSize: 17, fontWeight: "800" },
  actions: {
    gap: space.md,
    paddingTop: space.lg,
  },
  primaryBtn: {
    minHeight: space.tapLg,
    borderRadius: space.radius,
    backgroundColor: colors.primaryContainer,
    alignItems: "center",
    justifyContent: "center",
  },
  primaryText: {
    color: colors.onPrimaryContainer,
    fontSize: 16,
    fontWeight: "800",
  },
  secondaryBtn: {
    minHeight: space.tapLg,
    borderRadius: space.radius,
    borderWidth: 1.5,
    borderColor: colors.primaryContainer,
    alignItems: "center",
    justifyContent: "center",
  },
  secondaryText: {
    color: colors.onSurface,
    fontSize: 16,
    fontWeight: "700",
  },
});
