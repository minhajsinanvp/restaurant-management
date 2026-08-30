import { useEffect, useMemo, useState } from "react";
import { View, Text, Pressable, StyleSheet, SectionList } from "react-native";
import { colors } from "../theme";
import { api, unwrapList } from "../lib/api";
import { useCart } from "../lib/cart";

type MenuItem = {
  id: string; name: string; price: number; available: boolean; is_veg: boolean;
  category_id: string; category_name: string;
};

export function MenuScreen({ navigation }: { navigation: any }) {
  const [items, setItems] = useState<MenuItem[]>([]);
  const cart = useCart();

  useEffect(() => {
    api("/menu-items/").then((data) => setItems(unwrapList<MenuItem>(data))).catch(() => setItems([]));
  }, []);

  const sections = useMemo(() => {
    const map = new Map<string, MenuItem[]>();
    for (const item of items.filter((i) => i.available)) {
      const key = item.category_name || "Other";
      if (!map.has(key)) map.set(key, []);
      map.get(key)!.push(item);
    }
    return [...map.entries()].map(([title, data]) => ({ title, data }));
  }, [items]);

  return (
    <View style={styles.root}>
      <View style={styles.top}>
        <Pressable onPress={() => navigation.goBack()}><Text style={styles.back}>← Tables</Text></Pressable>
        <Text style={styles.title}>{cart.tableName || "Menu"}</Text>
        <Pressable onPress={() => navigation.navigate("Review")} disabled={cart.count === 0}>
          <Text style={[styles.cart, cart.count === 0 && { opacity: 0.4 }]}>Cart {cart.count}</Text>
        </Pressable>
      </View>
      <SectionList
        sections={sections}
        keyExtractor={(i) => i.id}
        contentContainerStyle={{ paddingBottom: 40 }}
        renderSectionHeader={({ section }) => <Text style={styles.section}>{section.title}</Text>}
        renderItem={({ item }) => (
          <Pressable style={styles.row} onPress={() => cart.add({ menuItemId: item.id, name: item.name, unitPrice: item.price })}>
            <View style={{ flex: 1 }}>
              <Text style={styles.name}>{item.name} {item.is_veg ? "· veg" : "· non-veg"}</Text>
              <Text style={styles.price}>₹{item.price}</Text>
            </View>
            <Text style={styles.add}>Add</Text>
          </Pressable>
        )}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: colors.bg, paddingTop: 52 },
  top: { flexDirection: "row", justifyContent: "space-between", alignItems: "center", paddingHorizontal: 16, marginBottom: 8 },
  back: { color: colors.gold },
  title: { color: colors.cream, fontSize: 18, fontWeight: "700" },
  cart: { color: colors.goldSoft, fontWeight: "700" },
  section: { color: colors.mute, paddingHorizontal: 16, paddingTop: 16, paddingBottom: 8, textTransform: "uppercase", letterSpacing: 1, fontSize: 12 },
  row: { marginHorizontal: 16, marginBottom: 8, backgroundColor: colors.elev, borderRadius: 14, borderWidth: 1, borderColor: colors.line, padding: 14, flexDirection: "row", alignItems: "center", gap: 12 },
  name: { color: colors.cream, fontSize: 16, fontWeight: "600" },
  price: { color: colors.gold, marginTop: 4 },
  add: { color: colors.bg, backgroundColor: colors.gold, paddingHorizontal: 12, paddingVertical: 8, borderRadius: 10, overflow: "hidden", fontWeight: "700" },
});
