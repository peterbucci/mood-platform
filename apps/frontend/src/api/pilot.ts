import type { Preferences } from "../reminders/schedule";
import { currentQuestionnaire } from "../utils/questionnaire";
import { apiGet, apiPost } from "./client";

export type Pilot = {
  id: string;
  status: "scheduled" | "active" | "finished" | "stopped";
  first_day: string;
  last_day: string;
  time_zone: string;
  questionnaire_version: string;
  elapsed_days: number;
};

export function currentPilot(signal: AbortSignal) {
  return apiGet<Pilot | null>("/diary/pilot/current", { signal });
}

export function startPilot(
  deviceId: string,
  preferences: Preferences,
  timeZone: string,
  signal: AbortSignal
) {
  return apiPost<Pilot>(
    "/diary/pilot/start",
    {
      consent: true,
      device_id: deviceId,
      preferences,
      time_zone: timeZone,
      questionnaire_version: currentQuestionnaire().version
    },
    { signal }
  );
}

export function stopPilot(id: string, signal: AbortSignal) {
  return apiPost<Pilot>(`/diary/pilot/${encodeURIComponent(id)}/stop`, undefined, { signal });
}
