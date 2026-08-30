import { useEffect, useState } from "react";
import {
  View, Text, TextInput, Pressable, StyleSheet, KeyboardAvoidingView, Platform,
} from "react-native";
import { colors } from "../theme";
import { brand } from "../brand";
import { getApiBase, setApiBase, staffLogin } from "../lib/api";

export function LoginScreen({ onLoggedIn }: { onLoggedIn: () => void }) {
  const [username, setUsername] = useState("");
  const [pin, setPin] = useState("");
  const [tenantSlug, setTenantSlug] = useState("bigdaycafe");
  const [apiUrl, setApiUrl] = useState("http://10.0.2.2:8000/api");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [pinVisible, setPinVisible] = useState(false);

  useEffect(() => {
    getApiBase().then(setApiUrl);
  }, []);

  async function submit() {
    setLoading(true);
    setError("");
    try {
      await setApiBase(apiUrl);
      await staffLogin(username, pin, tenantSlug || undefined);
      onLoggedIn();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Login failed");
    } finally {
      setLoading(false);
    }
  }

  return (
    <KeyboardAvoidingView style={styles.root} behavior={Platform.OS === "ios" ? "padding" : undefined}>
      <Text style={styles.brand}>{brand.name}</Text>
      <Text style={styles.sub}>Staff</Text>
      <View style={styles.card}>
        <Text style={styles.label}>API URL</Text>
        <TextInput style={styles.input} autoCapitalize="none" value={apiUrl} onChangeText={setApiUrl} placeholderTextColor={colors.mute} />
        <Text style={styles.label}>Restaurant code</Text>
        <TextInput style={styles.input} autoCapitalize="none" value={tenantSlug} onChangeText={setTenantSlug} placeholderTextColor={colors.mute} />
        <Text style={styles.label}>Username</Text>
        <TextInput style={styles.input} autoCapitalize="none" value={username} onChangeText={setUsername} />
        <Text style={styles.label}>PIN</Text>
        <View style={styles.passwordWrap}>
          <TextInput
            style={[styles.input, styles.passwordInput]}
            secureTextEntry={!pinVisible}
            keyboardType="number-pad"
            value={pin}
            onChangeText={setPin}
            maxLength={4}
          />
          <Pressable
            style={styles.eyeBtn}
            onPress={() => setPinVisible((v) => !v)}
            accessibilityLabel={pinVisible ? "Hide PIN" : "Show PIN"}
          >
            <Text style={styles.eyeIcon}>{pinVisible ? "Hide" : "👁"}</Text>
          </Pressable>
        </View>
        {error ? <Text style={styles.error}>{error}</Text> : null}
        <Pressable style={styles.btn} onPress={submit} disabled={loading}>
          <Text style={styles.btnText}>{loading ? "Signing in…" : "Enter floor"}</Text>
        </Pressable>
      </View>
    </KeyboardAvoidingView>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: colors.bg, justifyContent: "center", padding: 24 },
  brand: { color: colors.cream, fontSize: 32, fontWeight: "700", textAlign: "center" },
  sub: { color: colors.gold, fontSize: 16, textAlign: "center", marginBottom: 24, letterSpacing: 2 },
  card: { backgroundColor: colors.elev, borderRadius: 18, padding: 18, borderWidth: 1, borderColor: colors.line },
  label: { color: colors.mute, marginBottom: 6, marginTop: 10, fontSize: 13 },
  input: { backgroundColor: colors.bg, borderWidth: 1, borderColor: colors.line, borderRadius: 12, color: colors.cream, paddingHorizontal: 12, paddingVertical: 12 },
  passwordWrap: { position: "relative" },
  passwordInput: { paddingRight: 44 },
  eyeBtn: { position: "absolute", right: 4, top: 0, bottom: 0, width: 40, alignItems: "center", justifyContent: "center" },
  eyeIcon: { fontSize: 18, color: colors.mute },
  error: { color: "#E07070", marginTop: 10 },
  btn: { marginTop: 18, backgroundColor: colors.gold, borderRadius: 12, paddingVertical: 14, alignItems: "center" },
  btnText: { color: colors.bg, fontWeight: "700", fontSize: 16 },
});
