import type { PlannedReminder, Preferences } from "./schedule";

export type Reminder = PlannedReminder & {
  prompt_id: string;
  questionnaire_version: string;
  armed: boolean;
  dirty: boolean;
  started_at?: string;
  delivered_at?: string;
  cancelled_at?: string;
  finished?: boolean;
};

export type ReminderState = {
  deviceId: string;
  preferences: Preferences;
  events: Reminder[];
};

// Only expose the failed operation. Native errors can contain private data.
export class ReminderSetupError extends Error {
  constructor(readonly step: "channel" | "permission" | "clock" | "storage" | "schedule") {
    super(`Reminder setup failed at ${step}.`);
  }
}

export type PromptEvent = Omit<Reminder, "day" | "armed" | "dirty" | "finished">;

export function promptEvent(reminder: Reminder): PromptEvent {
  const {
    prompt_id,
    window,
    scheduled_at,
    time_zone,
    questionnaire_version,
    delivered_at,
    started_at,
    cancelled_at
  } = reminder;
  return {
    prompt_id,
    window,
    scheduled_at,
    time_zone,
    questionnaire_version,
    delivered_at,
    started_at,
    cancelled_at
  };
}

export type ReminderStatus =
  | "off"
  | "ready"
  | "denied"
  | "unsupported"
  | "error"
  | "syncPending"
  | "loading";

export type ReminderView = {
  deviceId?: string;
  preferences: Preferences | null;
  status: ReminderStatus;
};

export type NotificationDriver = {
  authorized: (request: boolean) => Promise<boolean>;
  pending: () => Promise<string[]>;
  schedule: (event: Reminder) => Promise<void>;
  cancel: (id: string) => Promise<void>;
};
