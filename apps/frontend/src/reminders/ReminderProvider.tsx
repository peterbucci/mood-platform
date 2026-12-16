import { useEffect, useState, type ReactNode } from "react";
import { AppState, Platform } from "react-native";

import { ReminderContext } from "../hooks/useReminders";
import { ReminderController } from "./controller";
import type { ReminderParams, ReminderView } from "./model";
import { notificationDriver, observeReminders } from "./notifications";

type Props = {
  children: ReactNode;
  ready: boolean;
  open: (params: ReminderParams) => void;
  consumedId?: string;
};

function localDay() {
  const now = new Date();
  return [
    Intl.DateTimeFormat().resolvedOptions().timeZone,
    now.getFullYear(),
    now.getMonth(),
    now.getDate()
  ].join("/");
}

export default function ReminderProvider({ children, ready, open, consumedId }: Props) {
  const [view, setView] = useState<ReminderView>({ preferences: null, status: "loading" });
  const [controller] = useState(() =>
    Platform.OS === "web" ? null : new ReminderController(notificationDriver, setView)
  );

  useEffect(() => {
    if (!controller || !ready) return;
    let mounted = true;
    let active = true;
    let day = localDay();
    const opening = new Set<string>(consumedId ? [consumedId] : []);
    const activate = () => {
      day = localDay();
      active = true;
      void controller.resume();
    };
    activate();
    const app = AppState.addEventListener("change", (state) => {
      if (state === "active") activate();
      else {
        active = false;
        controller.pause();
      }
    });
    const timer = setInterval(() => {
      if (active && localDay() !== day) activate();
    }, 60_000);
    const unsubscribe = observeReminders(
      (id) => {
        if (opening.has(id)) return;
        opening.add(id);
        void controller
          .open(id)
          .then((params) => {
            if (mounted && params) open(params);
          })
          .catch(() => setView((old) => ({ ...old, status: "error" })));
      },
      (id, at) => {
        void controller.record(id, "delivered_at", at);
      }
    );
    return () => {
      mounted = false;
      controller.pause();
      clearInterval(timer);
      app.remove();
      unsubscribe();
    };
  }, [controller, ready, open, consumedId]);

  if (!controller) return <>{children}</>;
  return (
    <ReminderContext.Provider
      value={{
        ...view,
        apply: controller.refresh,
        ownerChanged: () => {
          void controller.refresh();
        },
        started: (id, at) => {
          void controller.record(id, "started_at", at);
        },
        finished: (id) => {
          void controller.record(id, "finished");
        }
      }}
    >
      {children}
    </ReminderContext.Provider>
  );
}
