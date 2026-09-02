import { View, Text, StyleSheet, type ComponentProps } from "react-native";
import { MaterialDesignIcons } from "@react-native-vector-icons/material-design-icons";
import { colors, space } from "../theme";

type IconName = ComponentProps<typeof MaterialDesignIcons>["name"];

type Props = {
  icon?: IconName;
  title: string;
  subtitle?: string;
};

/** Centered empty state with icon graphic (orders / menu / lists). */
export function EmptyPlaceholder({
  icon = "clipboard-text-outline",
  title,
  subtitle,
}: Props) {
  return (
    <View style={styles.wrap} accessibilityRole="text">
      <View style={styles.iconRing}>
        <MaterialDesignIcons name={icon} size={48} color={colors.primary} />
      </View>
      <Text style={styles.title}>{title}</Text>
      {subtitle ? <Text style={styles.subtitle}>{subtitle}</Text> : null}
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: {
    alignItems: "center",
    justifyContent: "center",
    paddingHorizontal: space.xl,
    paddingTop: space.xxl * 2,
    paddingBottom: space.xxl,
  },
  iconRing: {
    width: 96,
    height: 96,
    borderRadius: 48,
    backgroundColor: colors.surfaceContainer,
    borderWidth: 1,
    borderColor: colors.outlineVariant,
    alignItems: "center",
    justifyContent: "center",
    marginBottom: space.lg,
  },
  title: {
    color: colors.onSurface,
    fontSize: 17,
    fontWeight: "700",
    textAlign: "center",
  },
  subtitle: {
    color: colors.onSurfaceVariant,
    fontSize: 14,
    lineHeight: 20,
    textAlign: "center",
    marginTop: space.sm,
    maxWidth: 280,
  },
});
