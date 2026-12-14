import {
  createContext,
  useContext,
  useEffect,
  useState,
  useSyncExternalStore,
  type ReactNode
} from "react";
import { AppState, Platform } from "react-native";

import { emptyQueue, PendingQueue } from "../offline/queue";

const QueueContext = createContext<PendingQueue | null>(null);
const inactive = () => emptyQueue;
const noop = async () => {};
const subscribe = () => () => {};

export function PendingCheckInsProvider({ children }: { children: ReactNode }) {
  // Browser tabs have no native SecureStore. Keep their authenticated online flow.
  const [queue] = useState(() => (Platform.OS === "web" ? null : new PendingQueue()));
  useEffect(() => {
    if (!queue) return;
    const subscription = AppState.addEventListener("change", (state) => {
      if (state === "active") void queue.resume();
      else queue.pause();
    });
    if (!AppState.currentState || AppState.currentState === "active") void queue.resume();
    return () => {
      subscription.remove();
      queue.pause();
    };
  }, [queue]);
  return <QueueContext.Provider value={queue}>{children}</QueueContext.Provider>;
}

export function usePendingCheckIns() {
  const queue = useContext(QueueContext);
  const state = useSyncExternalStore(
    queue?.subscribe ?? subscribe,
    queue?.getSnapshot ?? inactive,
    inactive
  );
  return {
    ...state,
    enqueue: queue?.enqueue,
    retryEntry: queue?.retryEntry ?? noop,
    deleteEntry: queue?.deleteEntry ?? noop,
    accessChanged: (available: boolean) => {
      if (available) void queue?.resume(true);
      else queue?.pause();
    }
  };
}
