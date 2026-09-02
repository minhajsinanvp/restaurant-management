import { ReactNode } from "react";
import {
  KeyboardAvoidingView,
  Modal,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  View,
  type StyleProp,
  type ViewStyle,
} from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { colors, space } from "../theme";

type Props = {
  visible: boolean;
  onClose: () => void;
  children: ReactNode;
  /** Extra offset above keyboard (headers / status bar). */
  keyboardVerticalOffset?: number;
  sheetStyle?: StyleProp<ViewStyle>;
};

/**
 * Bottom sheet modal that lifts above the software keyboard on iOS + Android.
 * Use for remark / note / any focused TextInput dialogs.
 */
export function KeyboardSafeSheet({
  visible,
  onClose,
  children,
  keyboardVerticalOffset = 0,
  sheetStyle,
}: Props) {
  const insets = useSafeAreaInsets();

  return (
    <Modal
      visible={visible}
      transparent
      animationType="fade"
      onRequestClose={onClose}
      statusBarTranslucent
    >
      <KeyboardAvoidingView
        style={styles.overlay}
        behavior={Platform.OS === "ios" ? "padding" : "height"}
        keyboardVerticalOffset={keyboardVerticalOffset}
      >
        <Pressable style={styles.dismiss} onPress={onClose} accessibilityLabel="Dismiss" />
        <View
          style={[
            styles.sheet,
            { paddingBottom: Math.max(insets.bottom, 16) },
            sheetStyle,
          ]}
        >
          <ScrollView
            keyboardShouldPersistTaps="handled"
            keyboardDismissMode="interactive"
            bounces={false}
            showsVerticalScrollIndicator={false}
            contentContainerStyle={styles.sheetContent}
          >
            {children}
          </ScrollView>
        </View>
      </KeyboardAvoidingView>
    </Modal>
  );
}

const styles = StyleSheet.create({
  overlay: {
    flex: 1,
    justifyContent: "flex-end",
    backgroundColor: "rgba(0,0,0,0.55)",
  },
  dismiss: {
    flex: 1,
  },
  sheet: {
    maxHeight: "88%",
    backgroundColor: colors.surfaceHigh,
    borderTopLeftRadius: space.xl,
    borderTopRightRadius: space.xl,
    paddingHorizontal: space.margin,
    paddingTop: space.lg,
    borderTopWidth: 1,
    borderColor: colors.outlineVariant,
  },
  sheetContent: {
    gap: space.sm,
    paddingBottom: space.sm,
  },
});
