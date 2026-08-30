import { useState } from "react";
import { View, Text, Pressable, StyleSheet, FlatList, Alert } from "react-native";
import { colors } from "../theme";
import { api } from "../lib/api";
import { useCart } from "../lib/cart";

export function ReviewScreen({ navigation }: { navigation: any }) {
  const cart = useCart();
  const [sending, setSending] = useState(false);

  async function sendOrder() {
    if (!cart.tableId || cart.lines.length === 0) return;
    setSending(true);
    try {
      await api("/orders/", {
        method: "POST",
        body: JSON.stringify({
          table_id: cart.tableId,
          items: cart.lines.map((l) => ({
            menu_item_id: l.menuItemId,
            name: l.name,
            unit_price: l.unitPrice,
            qty: l.qty,
            note: l.note,
          })),
        }),
      });
      Alert.alert("Sent", "Order sent to kitchen (print stub).");
      cart.clear();
      navigation.navigate("Tables");
    } catch (e) {
      Alert.alert("Error", e instanceof Error ? e.message : "Failed");
    } finally {
      setSending(false);
    }
  }

  return (
    <View style={styles.root}>
      <View style={styles.top}>
        <Pressable onPress={() => navigation.goBack()}><Text style={styles.back}>← Menu</Text></Pressable>
        <Text style={styles.title}>Review · {cart.tableName}</Text>
      </View>
      <FlatList
        data={cart.lines}
        keyExtractor={(l) => l.menuItemId}
        contentContainerStyle={{ padding: 16, gap: 10 }}
        ListEmptyComponent={<Text style={styles.empty}>Cart is empty</Text>}
        renderItem={({ item }) => (
          <View style={styles.row}>
            <View style={{ flex: 1 }}>
              <Text style={styles.name}>{item.name}</Text>
              <Text style={styles.meta}>₹{item.unitPrice} each</Text>
            </View>
            <View style={styles.qtyRow}>
              <Pressable onPress={() => cart.setQty(item.menuItemId, item.qty - 1)}><Text style={styles.qtyBtn}>−</Text></Pressable>
              <Text style={styles.qty}>{item.qty}</Text>
              <Pressable onPress={() => cart.setQty(item.menuItemId, item.qty + 1)}><Text style={styles.qtyBtn}>+</Text></Pressable>
            </View>
          </View>
        )}
      />
      <View style={styles.foot}>
        <Text style={styles.total}>Total ₹{cart.total}</Text>
        <Pressable style={[styles.btn, (sending || cart.count === 0) && { opacity: 0.5 }]} disabled={sending || cart.count === 0} onPress={sendOrder}>
          <Text style={styles.btnText}>{sending ? "Sending…" : "Send to kitchen"}</Text>
        </Pressable>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: colors.bg, paddingTop: 52 },
  top: { paddingHorizontal: 16, marginBottom: 8 },
  back: { color: colors.gold, marginBottom: 8 },
  title: { color: colors.cream, fontSize: 22, fontWeight: "700" },
  empty: { color: colors.mute },
  row: { backgroundColor: colors.elev, borderRadius: 14, borderWidth: 1, borderColor: colors.line, padding: 14, flexDirection: "row", alignItems: "center" },
  name: { color: colors.cream, fontWeight: "600", fontSize: 16 },
  meta: { color: colors.mute, marginTop: 4 },
  qtyRow: { flexDirection: "row", alignItems: "center", gap: 12 },
  qtyBtn: { color: colors.gold, fontSize: 22, width: 32, textAlign: "center" },
  qty: { color: colors.cream, fontWeight: "700", minWidth: 20, textAlign: "center" },
  foot: { borderTopWidth: 1, borderTopColor: colors.line, padding: 16, gap: 12 },
  total: { color: colors.cream, fontSize: 20, fontWeight: "700" },
  btn: { backgroundColor: colors.gold, borderRadius: 12, paddingVertical: 14, alignItems: "center" },
  btnText: { color: colors.bg, fontWeight: "700", fontSize: 16 },
});
