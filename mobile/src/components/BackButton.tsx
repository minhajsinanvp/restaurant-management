import { Pressable, StyleSheet, type StyleProp, type ViewStyle } from "react-native";
import { MaterialDesignIcons } from "@react-native-vector-icons/material-design-icons";
import { colors, space } from "../theme";
import { useLayoutScale } from "../lib/layout";

type Props = {
  onPress: () => void;
  style?: StyleProp<ViewStyle>;
  accessibilityLabel?: string;
};

/** Large back control for floor staff — easy thumb target. */
export function BackButton({
  onPress,
  style,
  accessibilityLabel = "Go back",
}: Props) {
  const layout = useLayoutScale();
  return (
    <Pressable
      onPress={onPress}
      accessibilityRole="button"
      accessibilityLabel={accessibilityLabel}
      hitSlop={space.hitSlop}
      style={({ pressed }) => [
        styles.btn,
        {
          width: layout.backTap,
          height: layout.backTap,
          opacity: pressed ? 0.7 : 1,
        },
        style,
      ]}
    >
      <MaterialDesignIcons
        name="arrow-left"
        size={layout.backGlyph}
        color={colors.primary}
      />
    </Pressable>
  );
}

const styles = StyleSheet.create({
  btn: {
    alignItems: "center",
    justifyContent: "center",
    borderRadius: 999,
  },
});
