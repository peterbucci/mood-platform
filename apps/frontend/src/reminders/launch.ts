import { type ReminderParams, reminderToOpen } from "./model";
import { lastReminderId } from "./notifications";
import { readReminders } from "./storage";

export type LaunchReminder = { id?: string; params?: ReminderParams };

// Called for an enrolled owner before the provider starts updating the protected schedule.
// Keep the response intact until navigation is ready, even if startup is interrupted.
export async function readLaunchReminder(): Promise<LaunchReminder> {
  const id = lastReminderId();
  if (!id) return {};
  try {
    const params = reminderToOpen(await readReminders(), id, Date.now());
    return params ? { id, params } : { id };
  } catch {
    // Suppress a second attempt by the live listener if the schedule is unreadable.
    return { id };
  }
}
