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

export type ReminderParams = { promptId: string; questionnaireVersion: string };

const retainMs = 14 * 86_400_000;

export function retainReminder(event: Reminder, now: number) {
  return event.dirty || Date.parse(event.scheduled_at) >= now - retainMs;
}

export function armedReminder(state: ReminderState, id: string) {
  return state.events.find((event) => event.prompt_id === id && event.armed && !event.cancelled_at);
}

// Use the same schedule and original questionnaire for cold launches and live taps.
// A tap does not establish when the OS delivered a reminder or when an answer began.
export function reminderToOpen(
  state: ReminderState | null | undefined,
  id: string,
  now: number
): ReminderParams | null {
  if (!state?.preferences.enabled) return null;
  const event = armedReminder(state, id);
  if (!event || event.finished || !retainReminder(event, now)) return null;
  if (Date.parse(event.scheduled_at) > now && !event.delivered_at) return null;
  return { promptId: id, questionnaireVersion: event.questionnaire_version };
}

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
