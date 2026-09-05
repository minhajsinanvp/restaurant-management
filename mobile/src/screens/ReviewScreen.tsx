import React, { memo, useCallback, useMemo, useRef, useState } from "react";
import {
  View, Text, Pressable, StyleSheet, FlatList, TextInput,
  ListRenderItem,
} from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { colors, space } from "../theme";
import { api } from "../lib/api";
import { CartLine, useCartActions, useCartState } from "../lib/cart";
import { cartLineKey, type Portion } from "../lib/portions";
import { enqueueOrder, flushQueue, newClientKey } from "../lib/offlineQueue";
import { AppRefreshControl } from "../components/AppRefreshControl";
import { KeyboardSafeSheet } from "../components/KeyboardSafeSheet";
import { AppDialog } from "../components/AppDialog";
import { OrderSentSheet, type OrderSentInfo } from "../components/OrderSentSheet";
import { BackButton } from "../components/BackButton";
import { EmptyPlaceholder } from "../components/EmptyPlaceholder";
import { PrinterStatusBar } from "../components/PrinterStatusBar";

const ReviewLine = memo(function ReviewLine({
  item,
  onDec,
  onInc,
  onNote,
  onDelete,
}: {
  item: CartLine;
  onDec: (id: string, qty: number, portion: Portion) => void;
  onInc: (id: string, qty: number, portion: Portion) => void;
  onNote: (id: string, portion: Portion, note?: string) => void;
  onDelete: (id: string, portion: Portion) => void;
}) {
  return (
    <View style={styles.card}>
      <View style={styles.cardTop}>
        <View style={styles.cardInfo}>
          <Text style={styles.name}>{item.name}</Text>
          {item.note ? (
            <Pressable onPress={() => onNote(item.menuItemId, item.portion, item.note)}>
              <Text style={styles.itemNote}>** {item.note}</Text>
            </Pressable>
          ) : null}
        </View>
        <Text style={styles.price}>₹{item.unitPrice * item.qty}</Text>
      </View>
      <View style={styles.cardActions}>
        <View style={styles.qtyPill}>
          <Pressable
            style={styles.qtyHit}
            onPress={() => onDec(item.menuItemId, item.qty - 1, item.portion)}
            hitSlop={{ top: 8, bottom: 8, left: 10, right: 4 }}
          >
            <Text style={styles.qtySym}>−</Text>
          </Pressable>
          <Text style={styles.qty}>{item.qty}</Text>
          <Pressable
            style={styles.qtyHit}
            onPress={() => onInc(item.menuItemId, item.qty + 1, item.portion)}
            hitSlop={{ top: 8, bottom: 8, left: 4, right: 10 }}
          >
            <Text style={styles.qtySym}>+</Text>
          </Pressable>
        </View>
        <View style={styles.rightActions}>
          <Pressable
            style={[styles.noteBtn, item.note ? styles.noteBtnActive : null]}
            onPress={() => onNote(item.menuItemId, item.portion, item.note)}
            hitSlop={8}
          >
            <Text style={[styles.noteBtnText, item.note ? styles.noteBtnTextActive : null]}>
              {item.note ? "Edit note" : "Add note"}
            </Text>
          </Pressable>
          <Pressable
            style={styles.deleteBtn}
            onPress={() => onDelete(item.menuItemId, item.portion)}
            hitSlop={8}
          >
            <Text style={styles.deleteText}>⌫</Text>
          </Pressable>
        </View>
      </View>
    </View>
  );
});

export function ReviewScreen({ navigation }: { navigation: any }) {
  const { tableId, tableName, lines, orderNote, count, total } = useCartState();
  const { setQty, setLineNote, setOrderNote, clearLines } = useCartActions();
  const [sending, setSending] = useState(false);
  const [noteItemId, setNoteItemId] = useState<string | null>(null);
  const [notePortion, setNotePortion] = useState<Portion>("FULL");
  const [noteDraft, setNoteDraft] = useState("");
  const [tableNoteOpen, setTableNoteOpen] = useState(false);
  const [tableNoteDraft, setTableNoteDraft] = useState("");
  const [refreshing, setRefreshing] = useState(false);
  const [sentInfo, setSentInfo] = useState<OrderSentInfo | null>(null);
  const [errorDialog, setErrorDialog] = useState<string | null>(null);
  const insets = useSafeAreaInsets();
  const listRef = useRef<FlatList<CartLine>>(null);

  const editingLine = useMemo(
    () =>
      noteItemId
        ? lines.find(
            (l) =>
              l.menuItemId === noteItemId && l.portion === notePortion,
          )
        : null,
    [noteItemId, notePortion, lines],
  );

  const onRefresh = useCallback(async () => {
    setRefreshing(true);
    try {
      if (tableId) {
        await api(`/tables/${tableId}/`);
      }
    } catch {
      // keep local cart; table check is best-effort
    } finally {
      setRefreshing(false);
    }
  }, [tableId]);

  const openNote = useCallback((menuItemId: string, portion: Portion, current?: string) => {
    setNoteItemId(menuItemId);
    setNotePortion(portion);
    setNoteDraft(current ?? "");
  }, []);

  const saveNote = useCallback(() => {
    if (!noteItemId) return;
    setLineNote(noteItemId, noteDraft.trim(), notePortion);
    setNoteItemId(null);
    setNoteDraft("");
  }, [noteItemId, notePortion, noteDraft, setLineNote]);

  const clearNote = useCallback(() => {
    if (!noteItemId) return;
    setLineNote(noteItemId, "", notePortion);
    setNoteItemId(null);
    setNoteDraft("");
  }, [noteItemId, notePortion, setLineNote]);

  const onDec = useCallback(
    (id: string, qty: number, portion: Portion) => setQty(id, qty, portion),
    [setQty],
  );
  const onInc = useCallback(
    (id: string, qty: number, portion: Portion) => setQty(id, qty, portion),
    [setQty],
  );
  const onDelete = useCallback(
    (id: string, portion: Portion) => setQty(id, 0, portion),
    [setQty],
  );

  const sendOrder = useCallback(async () => {
    if (!tableId || lines.length === 0) return;
    setSending(true);
    const clientKey = newClientKey();
    const payload = {
      table_id: tableId,
      note: orderNote.trim() || undefined,
      client_key: clientKey,
      items: lines.map((l) => ({
        menu_item_id: l.menuItemId,
        name: l.name,
        unit_price: l.unitPrice,
        qty: l.qty,
        portion: l.portion,
        note: (l.note || "").trim() || undefined,
      })),
    };
    try {
      // Flush any older queued orders first
      await flushQueue((path, body) =>
        api(path, { method: "POST", body: JSON.stringify(body) }),
      );
      const created = await api<{
        id: string;
        table_name?: string;
        placed_at?: string;
        items?: { qty: number }[];
      }>("/orders/", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      const itemCount = (created.items || []).reduce((s, i) => s + (i.qty || 0), 0) || count;
      clearLines();
      setSentInfo({
        id: created.id,
        tableName: created.table_name || tableName || "Table",
        placedAt: created.placed_at,
        itemCount,
      });
    } catch (e) {
      const msg = e instanceof Error ? e.message : "Failed to send order";
      const offline =
        /Network|Failed to fetch|network|cannot reach|timeout/i.test(msg) ||
        msg.includes("Network failed");
      if (offline) {
        await enqueueOrder({
          client_key: clientKey,
          table_id: tableId,
          table_name: tableName || undefined,
          note: payload.note,
          items: payload.items,
          created_at: new Date().toISOString(),
        });
        clearLines();
        setSentInfo({
          id: clientKey,
          tableName: tableName || "Table",
          placedAt: new Date().toISOString(),
          itemCount: count,
        });
        setErrorDialog(
          "Offline — order saved on this device and will auto-send when Wi‑Fi returns.",
        );
      } else {
        setErrorDialog(msg);
      }
    } finally {
      setSending(false);
    }
  }, [tableId, lines, orderNote, clearLines, tableName, count]);

  const backToTables = useCallback(() => {
    setSentInfo(null);
    navigation.navigate("Tabs", { screen: "Tables" });
  }, [navigation]);

  const addMore = useCallback(() => {
    setSentInfo(null);
    navigation.navigate("OrderMenu");
  }, [navigation]);

  const renderItem = useCallback<ListRenderItem<CartLine>>(
    ({ item }) => (
      <ReviewLine
        item={item}
        onDec={onDec}
        onInc={onInc}
        onNote={openNote}
        onDelete={onDelete}
      />
    ),
    [onDec, onInc, openNote, onDelete],
  );

  const listHeader = useMemo(
    () => (
      <View style={styles.sectionHead}>
        <Text style={styles.sectionTitle}>NEW ITEMS</Text>
        <Text style={styles.sectionMeta}>{count} Items</Text>
      </View>
    ),
    [count],
  );

  const listFooter = useMemo(
    () => (
      <View>
        <Text style={styles.noteLabel}>Special Instructions ({tableName || "Table"})</Text>
        <Pressable
          style={[styles.noteInput, styles.noteTapField]}
          onPress={() => {
            setTableNoteDraft(orderNote);
            setTableNoteOpen(true);
          }}
        >
          <Text
            style={orderNote ? styles.noteTapValue : styles.noteTapPlaceholder}
            numberOfLines={4}
          >
            {orderNote || "e.g. VIP guest, celebrate birthday… (tap to edit)"}
          </Text>
        </Pressable>
        <Text style={styles.noteHint}>
          Item remarks + table note show on kitchen print and serve board.
        </Text>
        <View style={styles.summary}>
          <View style={styles.summaryRow}>
            <Text style={styles.summaryMute}>Subtotal ({count} items)</Text>
            <Text style={styles.summaryMute}>₹{total}</Text>
          </View>
          <View style={styles.divider} />
          <View style={styles.summaryRow}>
            <Text style={styles.summaryTotal}>New Total</Text>
            <Text style={styles.summaryTotal}>₹{total}</Text>
          </View>
        </View>
      </View>
    ),
    [tableName, orderNote, count, total],
  );

  return (
    <View style={[styles.root, { paddingTop: insets.top }]}>
      <View style={styles.header}>
        <BackButton onPress={() => navigation.goBack()} />
        <View style={styles.headerCenter}>
          <Text style={styles.title}>Review Order</Text>
          <Text style={styles.table}>{tableName}</Text>
        </View>
        <View style={styles.iconBtn} />
      </View>

      <PrinterStatusBar />

      <FlatList
        ref={listRef}
        data={lines}
        keyExtractor={(l) => cartLineKey(l.menuItemId, l.portion)}
        contentContainerStyle={styles.list}
        keyboardShouldPersistTaps="handled"
        keyboardDismissMode="on-drag"
        ListHeaderComponent={listHeader}
        ListEmptyComponent={
          <EmptyPlaceholder
            icon="cart-outline"
            title="Nothing in this order"
            subtitle="Go back to the menu and add items."
          />
        }
        ListFooterComponent={listFooter}
        renderItem={renderItem}
        initialNumToRender={8}
        maxToRenderPerBatch={6}
        windowSize={5}
        removeClippedSubviews
        refreshControl={<AppRefreshControl refreshing={refreshing} onRefresh={onRefresh} />}
      />

      <View style={[styles.sticky, { paddingBottom: Math.max(insets.bottom, 12) }]}>
        <Pressable
          style={[styles.sendBtn, (sending || count === 0) && styles.sendDisabled]}
          disabled={sending || count === 0}
          onPress={sendOrder}
        >
          <Text style={styles.sendText}>{sending ? "Sending…" : "Send to Kitchen"}</Text>
        </Pressable>
        <Text style={styles.hint}>Prints in kitchen automatically</Text>
      </View>

      <KeyboardSafeSheet visible={!!noteItemId} onClose={() => setNoteItemId(null)}>
        <Text style={styles.modalTitle}>Item remark</Text>
        <Text style={styles.modalSub} numberOfLines={1}>
          {editingLine?.name || "Item"} — shown on kitchen + serve board
        </Text>
        <TextInput
          style={styles.modalInput}
          multiline
          autoFocus
          value={noteDraft}
          onChangeText={setNoteDraft}
          placeholder="e.g. no onion, less spicy, extra sauce..."
          placeholderTextColor={`${colors.onSurfaceVariant}80`}
          maxLength={200}
        />
        <View style={styles.modalActions}>
          <Pressable style={styles.clearBtn} onPress={editingLine?.note ? clearNote : () => setNoteItemId(null)}>
            <Text style={styles.clearText}>{editingLine?.note ? "Remove" : "Cancel"}</Text>
          </Pressable>
          <Pressable style={styles.saveBtn} onPress={saveNote}>
            <Text style={styles.saveText}>Save remark</Text>
          </Pressable>
        </View>
      </KeyboardSafeSheet>

      <KeyboardSafeSheet visible={tableNoteOpen} onClose={() => setTableNoteOpen(false)}>
        <Text style={styles.modalTitle}>Special instructions</Text>
        <Text style={styles.modalSub}>
          {tableName || "Table"} — VIP / birthday / allergen notes for kitchen & server
        </Text>
        <TextInput
          style={styles.modalInput}
          multiline
          autoFocus
          value={tableNoteDraft}
          onChangeText={setTableNoteDraft}
          placeholder="e.g. VIP guest, celebrate birthday..."
          placeholderTextColor={`${colors.onSurfaceVariant}80`}
          maxLength={300}
        />
        <View style={styles.modalActions}>
          <Pressable
            style={styles.clearBtn}
            onPress={() => {
              if (orderNote) {
                setOrderNote("");
                setTableNoteDraft("");
              }
              setTableNoteOpen(false);
            }}
          >
            <Text style={styles.clearText}>{orderNote ? "Clear" : "Cancel"}</Text>
          </Pressable>
          <Pressable
            style={styles.saveBtn}
            onPress={() => {
              setOrderNote(tableNoteDraft.trim());
              setTableNoteOpen(false);
            }}
          >
            <Text style={styles.saveText}>Save</Text>
          </Pressable>
        </View>
      </KeyboardSafeSheet>

      <OrderSentSheet
        visible={!!sentInfo}
        order={sentInfo}
        onBackToTables={backToTables}
        onAddMore={addMore}
      />

      <AppDialog
        visible={!!errorDialog}
        title="Could not send"
        message={errorDialog || ""}
        onClose={() => setErrorDialog(null)}
        primaryLabel="OK"
      />
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: colors.bg },
  header: {
    minHeight: space.tapLg, paddingHorizontal: space.margin,
    flexDirection: "row", alignItems: "center",
  },
  iconBtn: { width: 52, height: 52 },
  headerCenter: { flex: 1, alignItems: "center" },
  title: { color: colors.primary, fontSize: 20, fontWeight: "700" },
  table: { color: colors.onSurfaceVariant, fontSize: 12, marginTop: 2 },
  list: { padding: space.margin, gap: space.list, paddingBottom: 180, flexGrow: 1 },
  sectionHead: {
    flexDirection: "row", justifyContent: "space-between", alignItems: "center",
    paddingBottom: space.md, marginBottom: space.sm,
    borderBottomWidth: 1, borderBottomColor: "rgba(77,70,59,0.3)",
  },
  sectionTitle: { color: colors.onSurface, fontWeight: "700", fontSize: 14, letterSpacing: 0.5 },
  sectionMeta: { color: colors.primary, fontSize: 12 },
  card: { backgroundColor: colors.surfaceLow, borderRadius: space.radius, padding: space.lg },
  cardTop: { flexDirection: "row", justifyContent: "space-between", gap: space.md },
  cardInfo: { flex: 1, paddingRight: space.sm, gap: space.xs },
  name: { color: colors.onSurface, fontSize: 16, fontWeight: "600" },
  itemNote: { color: colors.primary, fontSize: 13, marginTop: space.xs, fontWeight: "600" },
  price: { color: colors.primary, fontSize: 18, fontWeight: "700" },
  cardActions: {
    flexDirection: "row", justifyContent: "space-between", alignItems: "center",
    marginTop: space.md, paddingTop: space.md,
    borderTopWidth: 1, borderTopColor: "rgba(53,53,53,0.5)",
  },
  qtyPill: {
    flexDirection: "row", alignItems: "center",
    backgroundColor: colors.surface, borderRadius: 999,
    borderWidth: 1, borderColor: "rgba(77,70,59,0.5)", padding: 2,
  },
  qtyHit: {
    minWidth: 48, minHeight: 48, alignItems: "center", justifyContent: "center",
  },
  qtySym: { color: colors.onSurfaceVariant, fontSize: 24, fontWeight: "700" },
  qty: {
    minWidth: 36, textAlign: "center", color: colors.onSurface,
    fontWeight: "800", fontSize: 17,
  },
  rightActions: { flexDirection: "row", gap: space.sm, alignItems: "center" },
  noteBtn: {
    minHeight: 48, paddingHorizontal: space.lg, borderRadius: 999,
    borderWidth: 1, borderColor: colors.outlineVariant, justifyContent: "center",
  },
  noteBtnActive: { borderColor: colors.primary, backgroundColor: "rgba(227,194,142,0.1)" },
  noteBtnText: { color: colors.onSurfaceVariant, fontSize: 13, fontWeight: "600" },
  noteBtnTextActive: { color: colors.primary },
  deleteBtn: {
    minWidth: 48, minHeight: 48, borderRadius: 24, alignItems: "center", justifyContent: "center",
    backgroundColor: "rgba(147,0,10,0.2)",
  },
  deleteText: { color: colors.error, fontSize: 18 },
  noteLabel: { color: colors.onSurface, fontWeight: "700", fontSize: 14, marginTop: space.xl, marginBottom: space.sm },
  noteInput: {
    minHeight: 80, backgroundColor: colors.surfaceLow, borderRadius: space.radius,
    borderWidth: 1, borderColor: colors.outlineVariant, padding: space.md,
    color: colors.onSurface, fontSize: 16, textAlignVertical: "top",
  },
  noteTapField: { justifyContent: "center" },
  noteTapPlaceholder: { color: `${colors.onSurfaceVariant}99`, fontSize: 15, lineHeight: 22 },
  noteTapValue: { color: colors.onSurface, fontSize: 15, lineHeight: 22, fontWeight: "600" },
  noteHint: { color: colors.onSurfaceVariant, fontSize: 12, marginTop: space.sm },
  summary: {
    marginTop: space.xl, backgroundColor: colors.surfaceHighest, borderRadius: space.radius,
    padding: space.lg, borderWidth: 1, borderColor: "rgba(77,70,59,0.3)", gap: space.md,
  },
  summaryRow: { flexDirection: "row", justifyContent: "space-between" },
  summaryMute: { color: colors.onSurfaceVariant, fontSize: 16 },
  summaryTotal: { color: colors.primary, fontSize: 20, fontWeight: "600" },
  divider: { height: 1, backgroundColor: "rgba(77,70,59,0.5)", marginVertical: space.xs },
  sticky: {
    position: "absolute", left: 0, right: 0, bottom: 0,
    backgroundColor: "rgba(14,14,14,0.95)", borderTopWidth: 1, borderTopColor: "rgba(77,70,59,0.3)",
    paddingHorizontal: space.margin, paddingTop: space.lg, gap: space.sm,
  },
  sendBtn: {
    minHeight: space.tapLg, backgroundColor: colors.primaryContainer, borderRadius: space.sm,
    alignItems: "center", justifyContent: "center",
  },
  sendDisabled: { opacity: 0.5 },
  sendText: { color: "#000", fontWeight: "800", fontSize: 16, letterSpacing: 0.4 },
  hint: { textAlign: "center", color: colors.onSurfaceVariant, fontSize: 12, marginTop: space.xs },
  modalOverlay: { flex: 1, justifyContent: "flex-end", backgroundColor: "rgba(0,0,0,0.55)" },
  modalDismiss: { flex: 1 },
  modalSheet: {
    backgroundColor: colors.surfaceHigh, borderTopLeftRadius: space.xl, borderTopRightRadius: space.xl,
    padding: space.margin, paddingTop: space.lg, borderTopWidth: 1, borderColor: colors.outlineVariant,
    gap: space.sm,
  },
  modalTitle: { color: colors.onSurface, fontSize: 18, fontWeight: "700" },
  modalSub: { color: colors.onSurfaceVariant, fontSize: 13, marginBottom: space.sm },
  modalInput: {
    minHeight: 96, backgroundColor: colors.surfaceLow, borderRadius: space.radius,
    borderWidth: 1, borderColor: colors.primary, padding: space.md,
    color: colors.onSurface, fontSize: 16, textAlignVertical: "top",
  },
  modalActions: { flexDirection: "row", gap: space.md, marginTop: space.lg },
  clearBtn: {
    flex: 1, minHeight: space.tapLg, borderRadius: space.sm, borderWidth: 1,
    borderColor: colors.outlineVariant, alignItems: "center", justifyContent: "center",
  },
  clearText: { color: colors.onSurfaceVariant, fontWeight: "600" },
  saveBtn: {
    flex: 2, minHeight: space.tapLg, borderRadius: space.sm, backgroundColor: colors.primaryContainer,
    alignItems: "center", justifyContent: "center",
  },
  saveText: { color: colors.onPrimaryContainer, fontWeight: "700" },
});
