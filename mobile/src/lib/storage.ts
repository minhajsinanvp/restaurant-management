import { createAsyncStorage } from "@react-native-async-storage/async-storage";

/** Native-backed storage (AsyncStorage v3). Avoid default export — it can resolve to web localStorage on device. */
export const storage = createAsyncStorage("ordermate");
