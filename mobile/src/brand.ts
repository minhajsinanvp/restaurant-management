import { NativeModules, Platform } from "react-native";

/**
 * Where the staff app talks to Django `/api`.
 *
 * Physical Android (USB): Metro uses localhost via `adb reverse tcp:8081`.
 * Also run: `adb reverse tcp:8000 tcp:8000` so API hits the Mac.
 * Use 127.0.0.1 not "localhost" (IPv6 ::1 breaks reverse).
 *
 * Emulator: 10.0.2.2
 * Same Wi‑Fi LAN: Metro host IP (Django must be `runserver 0.0.0.0:8000`).
 */
function resolveApiUrl(): string {
  if (!__DEV__) {
    return "https://api.example.com/api"; // replace for production builds
  }

  const scriptURL: string | undefined = NativeModules.SourceCode?.scriptURL;
  const fromMetro = scriptURL?.match(/^\w+:\/\/([^/:]+)/)?.[1];

  if (fromMetro && fromMetro !== "localhost" && fromMetro !== "127.0.0.1") {
    // Emulator packager host or LAN IP
    return `http://${fromMetro}:8000/api`;
  }

  if (Platform.OS === "android") {
    // USB device + adb reverse (prefer IPv4). Emulator without reverse still
    // often gets scriptURL=10.0.2.2 above.
    return "http://127.0.0.1:8000/api";
  }

  return "http://127.0.0.1:8000/api";
}

export const brand = {
  name: "MeelMate",
  tagline: "Staff app",
  apiUrl: resolveApiUrl(),
};
