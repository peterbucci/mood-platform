import { useCallback, useState } from "react";
import { useFocusEffect } from "@react-navigation/native";
import { AppState } from "react-native";

import { isApiError } from "../api/errors";

// Reload when returning from capture, an edit or a deletion. Cancel stale requests on blur.
export function useDiaryResource<T>(
  read: (signal: AbortSignal) => Promise<T>,
  refresh?: "onResume" | { intervalMs: number; while: (value: T) => boolean }
) {
  const [data, setData] = useState<T>();
  const [failure, setFailure] = useState<"access" | "load" | null>(null);
  const [attempt, setAttempt] = useState(0);
  useFocusEffect(
    useCallback(() => {
      let request: AbortController | undefined;
      let timer: ReturnType<typeof setTimeout> | undefined;
      setData(undefined);
      setFailure(null);

      const stop = () => {
        clearTimeout(timer);
        request?.abort();
        request = undefined;
      };
      async function load() {
        if (request) return;
        clearTimeout(timer);
        request = new AbortController();
        const { signal } = request;
        try {
          const value = await read(signal);
          if (signal.aborted) return;
          setData(value);
          setFailure(null);
          // Schedule only after the previous read completes, while this screen is visible.
          if (refresh && refresh !== "onResume" && refresh.while(value))
            timer = setTimeout(load, refresh.intervalMs);
        } catch (error: unknown) {
          if (signal.aborted) return;
          const status = isApiError(error) ? error.status : undefined;
          if (status && status < 500) setData(undefined);
          setFailure(status === 401 ? "access" : "load");
        } finally {
          if (!signal.aborted) request = undefined;
        }
      }
      const subscription =
        refresh &&
        AppState.addEventListener("change", (state) => {
          if (state === "active") void load();
          else stop();
        });
      if (!refresh || !AppState.currentState || AppState.currentState === "active") void load();
      return () => {
        subscription?.remove();
        stop();
      };
    }, [read, attempt, refresh])
  );
  return {
    data,
    setData,
    failed: failure !== null,
    needsAccess: failure === "access",
    retry: () => setAttempt((value) => value + 1)
  };
}
