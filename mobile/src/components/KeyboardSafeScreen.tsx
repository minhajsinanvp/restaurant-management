import { ReactNode, useEffect, useRef } from "react";
import {
  KeyboardAvoidingView,
  Platform,
  ScrollView,
  StyleSheet,
  type StyleProp,
  type ViewStyle,
  type ScrollViewProps,
} from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { colors } from "../theme";

type Props = {
  children: ReactNode;
  style?: StyleProp<ViewStyle>;
  contentContainerStyle?: StyleProp<ViewStyle>;
  /** Scroll to end when keyboard opens (useful for bottom fields). */
  scrollOnKeyboard?: boolean;
} & Pick<ScrollViewProps, "keyboardShouldPersistTaps">;

/**
 * Full-screen form wrapper: scroll + avoid keyboard so inputs stay visible.
 */
export function KeyboardSafeScreen({
  children,
  style,
  contentContainerStyle,
  scrollOnKeyboard = true,
  keyboardShouldPersistTaps = "handled",
}: Props) {
  const insets = useSafeAreaInsets();
  const scrollRef = useRef<ScrollView>(null);

  useEffect(() => {
    if (!scrollOnKeyboard) return;
    const show = Platform.OS === "ios" ? "keyboardWillShow" : "keyboardDidShow";
    const { Keyboard } = require("react-native");
    const sub = Keyboard.addListener(show, () => {
      requestAnimationFrame(() => {
        scrollRef.current?.scrollToEnd({ animated: true });
      });
    });
    return () => sub.remove();
  }, [scrollOnKeyboard]);

  return (
    <KeyboardAvoidingView
      style={[styles.root, style]}
      behavior={Platform.OS === "ios" ? "padding" : "height"}
      keyboardVerticalOffset={Platform.OS === "ios" ? insets.top : 0}
    >
      <ScrollView
        ref={scrollRef}
        keyboardShouldPersistTaps={keyboardShouldPersistTaps}
        keyboardDismissMode="on-drag"
        contentContainerStyle={[styles.content, contentContainerStyle]}
        showsVerticalScrollIndicator={false}
      >
        {children}
      </ScrollView>
    </KeyboardAvoidingView>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: colors.bg },
  content: { flexGrow: 1 },
});
