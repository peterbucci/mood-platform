import { useCallback, useState } from "react";
import { useFocusEffect } from "@react-navigation/native";

// Reload when returning from capture, an edit or a deletion. Cancel stale requests on blur.
export function useDiaryResource<T>(read: (signal: AbortSignal) => Promise<T>) {
  const [data, setData] = useState<T>();
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useFocusEffect(
    useCallback(() => {
      const controller = new AbortController();
      const { signal } = controller;
      setData(undefined);
      setFailed(false);
      read(signal)
        .then((value) => {
          if (!signal.aborted) setData(value);
        })
        .catch(() => {
          if (!signal.aborted) setFailed(true);
        });
      return () => controller.abort();
    }, [read, attempt])
  );
  return { data, setData, failed, retry: () => setAttempt((value) => value + 1) };
}
