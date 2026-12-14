import { useCallback, useState } from "react";
import { useFocusEffect } from "@react-navigation/native";

import { isApiError } from "../api/errors";

// Reload when returning from capture, an edit or a deletion. Cancel stale requests on blur.
export function useDiaryResource<T>(read: (signal: AbortSignal) => Promise<T>) {
  const [data, setData] = useState<T>();
  const [failure, setFailure] = useState<"access" | "load" | null>(null);
  const [attempt, setAttempt] = useState(0);
  useFocusEffect(
    useCallback(() => {
      const controller = new AbortController();
      const { signal } = controller;
      setData(undefined);
      setFailure(null);
      read(signal)
        .then((value) => {
          if (!signal.aborted) setData(value);
        })
        .catch((error: unknown) => {
          if (!signal.aborted) {
            setFailure(isApiError(error) && error.status === 401 ? "access" : "load");
          }
        });
      return () => controller.abort();
    }, [read, attempt])
  );
  return {
    data,
    setData,
    failed: failure !== null,
    needsAccess: failure === "access",
    retry: () => setAttempt((value) => value + 1)
  };
}
