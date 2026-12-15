import { createContext, useContext } from "react";

import type { ReminderView } from "../reminders/model";
import type { Preferences } from "../reminders/schedule";

type Reminders = ReminderView & {
  apply: (preferences: Preferences) => Promise<void>;
  ownerChanged: () => void;
  started: (prompt: string, at: string) => void;
  finished: (prompt: string) => void;
};

export const ReminderContext = createContext<Reminders>({
  preferences: null,
  status: "unsupported",
  apply: async () => {},
  ownerChanged: () => {},
  started: () => {},
  finished: () => {}
});

export function useReminders() {
  return useContext(ReminderContext);
}
