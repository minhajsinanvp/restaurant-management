import { useState } from "react";
import {
  View, Text, TextInput, Pressable, StyleSheet,
} from "react-native";
import { colors, space } from "../theme";
import { brand } from "../brand";
import { staffLogin } from "../lib/api";
import { Screen } from "../components/Screen";
import { KeyboardSafeScreen } from "../components/KeyboardSafeScreen";

export function LoginScreen({ onLoggedIn }: { onLoggedIn: () => void }) {
  const [username, setUsername] = useState("arjun");
  const [pin, setPin] = useState("1234");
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
        <View style={styles.logo}>
          <Text style={styles.logoText}>BD</Text>
        </View>
        <Text style={styles.title}>Sign in to take orders</Text>
        <Text style={styles.sub}>Enter your credentials to access the floor plan.</Text>

        <Text style={styles.label}>Username</Text>
        <View style={styles.field}>
          <Text style={styles.fieldIcon}>👤</Text>
          <TextInput
            style={styles.input}
            autoCapitalize="none"
            value={username}
            onChangeText={setUsername}
            placeholder="arjun"
            placeholderTextColor={`${colors.onSurfaceVariant}80`}
          />
        </View>

        <Text style={styles.label}>Access PIN</Text>
        <View style={styles.field}>
          <Text style={styles.fieldIcon}>#</Text>
          <TextInput
            style={[styles.input, styles.pinInput]}
            secureTextEntry={!pinVisible}
            keyboardType="number-pad"
            value={pin}
            onChangeText={setPin}
            maxLength={4}
            placeholder="1234"
            placeholderTextColor={`${colors.onSurfaceVariant}80`}
          />
          <Pressable style={styles.eyeBtn} onPress={() => setPinVisible((v) => !v)}>
            <Text style={styles.eyeText}>{pinVisible ? "Hide" : "Show"}</Text>
          </Pressable>
        </View>

        {error ? <Text style={styles.error}>{error}</Text> : null}

        <Pressable style={styles.btn} onPress={submit} disabled={loading}>
          <Text style={styles.btnText}>{loading ? "Signing in…" : "Log In"}</Text>
          <Text style={styles.btnArrow}>→</Text>
        </Pressable>

        <Text style={styles.help}>Demo: arjun floor · meera server · ravi kitchen · PIN 1234</Text>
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
    width: 88,
    height: 88,
    borderRadius: 44,
    backgroundColor: colors.primaryContainer,
    alignItems: "center",
    justifyContent: "center",
    marginBottom: space.lg,
  },
  logoText: { color: colors.onPrimaryContainer, fontWeight: "800", fontSize: 28 },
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
  fieldIcon: { fontSize: 16, marginRight: space.sm },
  input: { flex: 1, color: colors.onSurface, fontSize: 16, paddingVertical: space.sm },
  pinInput: { letterSpacing: 8 },
  eyeBtn: { paddingHorizontal: space.sm, paddingVertical: space.sm },
  eyeText: { color: colors.primary, fontWeight: "700", fontSize: 13 },
  error: { color: colors.error, marginBottom: space.md, textAlign: "center" },
  btn: {
    backgroundColor: colors.primaryContainer, minHeight: space.tapLg, borderRadius: space.radius,
    flexDirection: "row", alignItems: "center", justifyContent: "center", gap: space.sm,
    marginTop: space.sm,
  },
  btnText: { color: colors.onPrimaryContainer, fontWeight: "800", fontSize: 16 },
  btnArrow: { color: colors.onPrimaryContainer, fontSize: 18, fontWeight: "700" },
  help: { color: colors.onSurfaceVariant, textAlign: "center", marginTop: space.lg, fontSize: 12 },
  brandHint: { color: colors.onSurfaceVariant, textAlign: "center", marginTop: space.sm, fontSize: 11 },
});
