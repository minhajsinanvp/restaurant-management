import { useState } from "react";
import {
  View, Text, TextInput, Pressable, StyleSheet,
} from "react-native";
import { MaterialDesignIcons } from "@react-native-vector-icons/material-design-icons";
import { colors, space } from "../theme";
import { brand } from "../brand";
import { staffLogin } from "../lib/api";
import { BrandLogo } from "../components/BrandLogo";
import { Screen } from "../components/Screen";
import { KeyboardSafeScreen } from "../components/KeyboardSafeScreen";

export function LoginScreen({ onLoggedIn }: { onLoggedIn: () => void }) {
  const [username, setUsername] = useState("");
  const [pin, setPin] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [pinVisible, setPinVisible] = useState(false);

  async function submit() {
    setLoading(true);
    setError("");
    try {
      await staffLogin(username, pin);
      onLoggedIn();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Login failed");
    } finally {
      setLoading(false);
    }
  }

  return (
    <Screen edges={["top", "bottom"]}>
      <KeyboardSafeScreen contentContainerStyle={styles.form}>
        <BrandLogo size={88} style={styles.logo} />
        <Text style={styles.title}>Sign in to take orders</Text>
        <Text style={styles.sub}>Enter your credentials to access the floor plan.</Text>

        <Text style={styles.label}>Staff username</Text>
        <View style={styles.field}>
          <MaterialDesignIcons
            name="badge-account"
            size={22}
            color={colors.primary}
            style={styles.fieldIcon}
          />
          <TextInput
            style={styles.input}
            autoCapitalize="none"
            value={username}
            onChangeText={setUsername}
            placeholder="Staff username"
            placeholderTextColor={`${colors.onSurfaceVariant}80`}
            autoComplete="username"
            accessibilityLabel="Staff username"
          />
        </View>

        <Text style={styles.label}>Access PIN</Text>
        <View style={styles.field}>
          <MaterialDesignIcons
            name="lock"
            size={22}
            color={colors.primary}
            style={styles.fieldIcon}
          />
          <TextInput
            style={[styles.input, styles.pinInput]}
            secureTextEntry={!pinVisible}
            keyboardType="number-pad"
            value={pin}
            onChangeText={setPin}
            maxLength={4}
            placeholder="4-digit PIN"
            placeholderTextColor={`${colors.onSurfaceVariant}80`}
            accessibilityLabel="Access PIN"
          />
          <Pressable
            style={styles.eyeBtn}
            onPress={() => setPinVisible((v) => !v)}
            accessibilityRole="button"
            accessibilityLabel={pinVisible ? "Hide PIN" : "Show PIN"}
            hitSlop={space.hitSlop}
          >
            <MaterialDesignIcons
              name={pinVisible ? "eye-off" : "eye"}
              size={22}
              color={colors.primary}
            />
          </Pressable>
        </View>

        {error ? <Text style={styles.error}>{error}</Text> : null}

        <Pressable
          style={({ pressed }) => [styles.btn, pressed && styles.btnPressed]}
          onPress={submit}
          disabled={loading}
        >
          <Text style={styles.btnText}>{loading ? "Signing in…" : "Log In"}</Text>
          <MaterialDesignIcons
            name="arrow-right"
            size={22}
            color={colors.onPrimaryContainer}
          />
        </Pressable>

        <Text style={styles.brandHint}>{brand.name}</Text>
      </KeyboardSafeScreen>
    </Screen>
  );
}

const styles = StyleSheet.create({
  form: {
    justifyContent: "center",
    paddingHorizontal: space.margin,
    paddingVertical: space.xl,
  },
  logo: {
    alignSelf: "center",
    marginBottom: space.lg,
  },
  title: { color: colors.onSurface, fontSize: 22, fontWeight: "700", textAlign: "center" },
  sub: {
    color: colors.onSurfaceVariant, fontSize: 14, textAlign: "center",
    marginTop: space.sm, marginBottom: space.xl,
  },
  label: { color: colors.onSurfaceVariant, fontSize: 13, fontWeight: "600", marginBottom: space.sm },
  field: {
    flexDirection: "row", alignItems: "center",
    backgroundColor: colors.surfaceLow, borderRadius: space.radius,
    borderWidth: 1, borderColor: colors.outlineVariant,
    minHeight: space.tapLg, marginBottom: space.lg, paddingHorizontal: space.md,
  },
  fieldIcon: { marginRight: space.sm },
  input: { flex: 1, color: colors.onSurface, fontSize: 16, paddingVertical: space.sm },
  pinInput: { letterSpacing: 6 },
  eyeBtn: {
    width: 40,
    height: 40,
    alignItems: "center",
    justifyContent: "center",
  },
  error: { color: colors.error, marginBottom: space.md, textAlign: "center" },
  btn: {
    backgroundColor: colors.primaryContainer, minHeight: space.tapLg, borderRadius: space.radius,
    flexDirection: "row", alignItems: "center", justifyContent: "center", gap: space.sm,
    marginTop: space.sm,
  },
  btnPressed: { opacity: 0.88 },
  btnText: { color: colors.onPrimaryContainer, fontWeight: "800", fontSize: 16 },
  brandHint: { color: colors.onSurfaceVariant, textAlign: "center", marginTop: space.lg, fontSize: 11 },
});
