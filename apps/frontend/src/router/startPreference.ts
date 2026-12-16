import * as SecureStore from "expo-secure-store";
import { Platform } from "react-native";

import { resolveStart, type StartDestination } from "./destinations";

const key = "mood.start.v1";
let pending = Promise.resolve();

export async function readStart(): Promise<StartDestination> {
  // Returning to Settings can race a write started just before leaving it.
  await pending;
  const stored =
    Platform.OS === "web"
      ? globalThis.localStorage.getItem(key)
      : await SecureStore.getItemAsync(key);
  return resolveStart(stored);
}

export function saveStart(name: StartDestination): Promise<void> {
  const write = pending.then(() => {
    if (Platform.OS === "web") return globalThis.localStorage.setItem(key, name);
    return SecureStore.setItemAsync(key, name, {
      keychainAccessible: SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY
    });
  });
  // The caller handles errors. A failed write must not block the next read or retry.
  pending = write.catch(() => undefined);
  return write;
}
