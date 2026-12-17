import { useFocusEffect } from "@react-navigation/native";
import { useCallback, useRef, useState } from "react";
import { AppState, Linking, Platform } from "react-native";

import { isApiError } from "../api/errors";
import { startGoogleHealth, unlinkGoogleHealth } from "../api/wearables";

type Phase = "idle" | "start" | "browser" | "confirm" | "unlink";
type Notice = { message: string; tone: "success" | "warning" };

async function openGoogleHealth(signal: AbortSignal) {
  if (Platform.OS !== "web") {
    const url = await startGoogleHealth(signal);
    if (!signal.aborted) await Linking.openURL(url);
    return;
  }
  // Open during the tap to avoid popup blocking. The original tab holds the
  // in-memory owner key and must stay open throughout sign-in.
  const tab = window.open("about:blank", "_blank");
  if (!tab) throw new Error("Browser tab unavailable.");
  tab.opener = null;
  try {
    const url = await startGoogleHealth(signal);
    if (signal.aborted) tab.close();
    else if (tab.closed) throw new Error("Browser tab closed.");
    else tab.location.replace(url);
  } catch (error) {
    tab.close();
    throw error;
  }
}

export function useGoogleHealth(reload: () => void) {
  const request = useRef<AbortController | null>(null);
  const [phase, setPhase] = useState<Phase>("idle");
  const [notice, setNotice] = useState<Notice>();

  useFocusEffect(
    useCallback(() => {
      setPhase("idle");
      setNotice(undefined);
      return () => {
        request.current?.abort();
        request.current = null;
      };
    }, [])
  );

  const refresh = useCallback(() => {
    setPhase("idle");
    setNotice(undefined);
    reload();
  }, [reload]);

  useFocusEffect(
    useCallback(() => {
      // Returning from Google or the watch app only reloads the diary's saved status.
      if (phase !== "browser" && phase !== "idle") return;
      if (Platform.OS === "web") {
        if (phase !== "browser") return;
        window.addEventListener("focus", refresh);
        return () => window.removeEventListener("focus", refresh);
      }
      const subscription = AppState.addEventListener("change", (state) => {
        if (state !== "active" || request.current) return;
        if (phase === "browser") refresh();
        else reload();
      });
      return () => subscription?.remove();
    }, [phase, refresh, reload])
  );

  async function run(action: "start" | "unlink") {
    if (request.current) return;
    const controller = new AbortController();
    const { signal } = controller;
    request.current = controller;
    setPhase(action);
    setNotice(undefined);
    try {
      if (action === "start") {
        await openGoogleHealth(signal);
        if (!signal.aborted) setPhase("browser");
        return;
      }
      const result = await unlinkGoogleHealth(signal);
      if (signal.aborted) return;
      setPhase("idle");
      setNotice(
        result === "unconfirmed"
          ? {
              tone: "warning",
              message:
                "Disconnected here. Google didn’t confirm removal. In your Google Account, open third-party connections and remove this app’s access."
            }
          : {
              tone: "success",
              message: "Disconnected. Your diary and past readings are still here."
            }
      );
      reload();
    } catch (error) {
      if (signal.aborted) return;
      setPhase("idle");
      if (isApiError(error) && (error.status === 401 || error.status === 409)) {
        refresh();
        return;
      }
      setNotice({
        tone: "warning",
        message:
          action === "unlink"
            ? "We couldn’t confirm disconnection. Refresh the status and try again if needed."
            : Platform.OS === "web"
              ? "Couldn’t open Google. Allow this site to open a new tab, then try again."
              : "Couldn’t open Google. Check your connection and try again."
      });
    } finally {
      if (request.current === controller) request.current = null;
    }
  }

  return {
    phase,
    notice,
    refresh,
    connect: () => void run("start"),
    confirm: () => setPhase("confirm"),
    cancel: () => setPhase("idle"),
    disconnect: () => void run("unlink")
  };
}
