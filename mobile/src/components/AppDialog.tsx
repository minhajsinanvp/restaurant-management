import { ReactNode } from "react";
import { View, Text, Pressable, StyleSheet } from "react-native";
import { colors, space } from "../theme";
import { KeyboardSafeSheet } from "./KeyboardSafeSheet";

type Props = {
  visible: boolean;
  title: string;
  message?: string;
  onClose: () => void;
  primaryLabel?: string;
  onPrimary?: () => void;
  secondaryLabel?: string;
  onSecondary?: () => void;
  tone?: "default" | "danger";
  children?: ReactNode;
};

/** Designed app dialog — use instead of Alert.alert. */
export function AppDialog({
  visible,
  title,
  message,
  onClose,
  primaryLabel = "OK",
  onPrimary,
  secondaryLabel,
  onSecondary,
  tone = "default",
  children,
}: Props) {
  return (
    <KeyboardSafeSheet visible={visible} onClose={onClose}>
      <Text style={styles.title}>{title}</Text>
      {message ? <Text style={styles.message}>{message}</Text> : null}
      {children}
      <View style={styles.actions}>
        {secondaryLabel ? (
          <Pressable
            style={styles.secondaryBtn}
            onPress={onSecondary ?? onClose}
          >
            <Text style={styles.secondaryText}>{secondaryLabel}</Text>
          </Pressable>
        ) : null}
        <Pressable
          style={[styles.primaryBtn, tone === "danger" && styles.dangerBtn]}
          onPress={onPrimary ?? onClose}
        >
          <Text style={[styles.primaryText, tone === "danger" && styles.dangerText]}>
            {primaryLabel}
          </Text>
        </Pressable>
      </View>
    </KeyboardSafeSheet>
  );
}

const styles = StyleSheet.create({
  title: {
    color: colors.onSurface,
    fontSize: 20,
    fontWeight: "800",
  },
  message: {
    color: colors.onSurfaceVariant,
    fontSize: 14,
    lineHeight: 20,
    marginTop: space.sm,
    marginBottom: space.md,
  },
  actions: {
    flexDirection: "row",
    gap: space.md,
    marginTop: space.lg,
  },
  secondaryBtn: {
    flex: 1,
    minHeight: space.tapLg,
    borderRadius: space.radius,
    borderWidth: 1,
    borderColor: colors.outlineVariant,
    alignItems: "center",
    justifyContent: "center",
  },
  secondaryText: { color: colors.onSurfaceVariant, fontWeight: "700", fontSize: 15 },
  primaryBtn: {
    flex: 1,
    minHeight: space.tapLg,
    borderRadius: space.radius,
    backgroundColor: colors.primaryContainer,
    alignItems: "center",
    justifyContent: "center",
  },
  primaryText: { color: colors.onPrimaryContainer, fontWeight: "800", fontSize: 15 },
  dangerBtn: { backgroundColor: colors.errorContainer },
  dangerText: { color: colors.onErrorContainer },
});
