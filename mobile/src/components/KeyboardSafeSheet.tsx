import { ReactNode, useEffect, useState } from "react";
import {
  Keyboard,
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
  keyboardVerticalOffset?: number;
  sheetStyle?: StyleProp<ViewStyle>;
};

/**
 * Bottom sheet that stays above the software keyboard (iOS + Android).
 */
export function KeyboardSafeSheet({
  visible,
  onClose,
  children,
  keyboardVerticalOffset = 0,
  sheetStyle,
}: Props) {
  const insets = useSafeAreaInsets();
  const [kbHeight, setKbHeight] = useState(0);

  useEffect(() => {
    if (!visible) {
      setKbHeight(0);
      return;
    }
    const show = Platform.OS === "ios" ? "keyboardWillShow" : "keyboardDidShow";
    const hide = Platform.OS === "ios" ? "keyboardWillHide" : "keyboardDidHide";
    const subShow = Keyboard.addListener(show, (e) => {
      setKbHeight(e.endCoordinates?.height ?? 0);
    });
    const subHide = Keyboard.addListener(hide, () => setKbHeight(0));
    return () => {
      subShow.remove();
      subHide.remove();
    };
  }, [visible]);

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
        behavior={Platform.OS === "ios" ? "padding" : undefined}
        keyboardVerticalOffset={keyboardVerticalOffset}
      >
        <Pressable style={styles.dismiss} onPress={onClose} accessibilityLabel="Dismiss" />
        <View
          style={[
            styles.sheet,
            {
              paddingBottom: Math.max(insets.bottom, 16) + (Platform.OS === "android" ? kbHeight : 0),
              marginBottom: Platform.OS === "ios" ? 0 : 0,
            },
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
