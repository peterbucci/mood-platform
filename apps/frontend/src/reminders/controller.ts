import { randomUUID } from "expo-crypto";

import { readOwnerKey } from "../api/ownerKey";
import { syncPrompts } from "../api/prompts";
import { currentQuestionnaire } from "../utils/questionnaire";
import {
  type NotificationDriver,
  type Reminder,
  ReminderSetupError,
  type ReminderState,
  type ReminderView,
  promptEvent
} from "./model";
import {
  defaultPreferences,
  planReminders,
  type Preferences,
  validatePreferences
} from "./schedule";
import { readReminders, saveReminders } from "./storage";

const horizon = 14;
const retainMs = 14 * 86_400_000;
const instant = (item: Reminder) => Date.parse(item.scheduled_at);
const pendingSync = (item: Reminder) => item.armed && item.dirty;

async function setupStep<T>(step: ReminderSetupError["step"], run: () => T | Promise<T>) {
  try {
    return await run();
  } catch (error) {
    if (error instanceof ReminderSetupError) throw error;
    throw new ReminderSetupError(step);
  }
}

export class ReminderController {
  private state?: ReminderState;
  private tail = Promise.resolve();
  private request?: AbortController;
  private retry?: ReturnType<typeof setTimeout>;
  private active = false;
  private enrolled = false;
  private failures = 0;
  private syncingAgain = false;
  private view: ReminderView = { preferences: null, status: "loading" };

  constructor(
    private driver: NotificationDriver,
    private notify: (view: ReminderView) => void,
    private now = () => new Date(),
    private zone = () => Intl.DateTimeFormat().resolvedOptions().timeZone
  ) {}

  private publish(status: ReminderView["status"]) {
    this.view = {
      deviceId: this.enrolled ? this.state?.deviceId : undefined,
      preferences: this.enrolled ? (this.state?.preferences ?? null) : null,
      status
    };
    this.notify(this.view);
  }

  // Serialize local changes only. A disconnected API cannot block cancellation or a check-in.
  private change<T>(fn: () => Promise<T>): Promise<T> {
    const next = this.tail.then(fn);
    this.tail = next.then(
      () => {},
      () => this.publish("error")
    );
    return next;
  }

  pause() {
    this.active = false;
    this.request?.abort();
    clearTimeout(this.retry);
  }

  resume = () => {
    this.active = true;
    this.failures = 0;
    return this.refresh();
  };

  refresh = (edit?: Preferences) =>
    this.change(async () => {
      if (edit && validatePreferences(edit)) throw new Error("Invalid reminder preferences.");
      const enrolled = !!(await setupStep("storage", readOwnerKey));
      this.enrolled = enrolled;
      if (!enrolled) {
        this.request?.abort();
        clearTimeout(this.retry);
      }
      const state = this.state ??
        (await setupStep("storage", readReminders)) ?? {
          deviceId: randomUUID(),
          preferences: defaultPreferences(randomUUID()),
          events: []
        };
      this.state = state;
      const prefs = edit ?? state.preferences;
      const requested = enrolled && prefs.enabled;
      const allowed =
        requested && (await setupStep("permission", () => this.driver.authorized(!!edit)));
      const preferences = { ...prefs, enabled: allowed, seed: state.preferences.seed };
      const now = this.now();
      const plans = allowed
        ? await setupStep("clock", () => planReminders(preferences, now, this.zone(), horizon))
        : [];
      const scheduled = new Set(await setupStep("schedule", () => this.driver.pending()));
      const events = state.events
        .filter((event) => event.dirty || instant(event) >= now.getTime() - retainMs)
        .map((event) => ({ ...event }));
      const keep = new Set<string>();

      for (const event of events) {
        if (event.cancelled_at) continue;
        if (scheduled.has(event.prompt_id)) event.armed = true;
        const index = plans.findIndex(
          (item) => item.day === event.day && item.window === event.window
        );
        const plan = plans[index];
        if (
          instant(event) <= now.getTime() ||
          event.delivered_at ||
          event.started_at ||
          event.finished
        ) {
          // A past draw consumes its slot even if the local zone changes or the OS never fired.
          if (event.armed && plan) plans.splice(index, 1);
          continue;
        }
        if (
          plan &&
          event.scheduled_at === plan.scheduled_at &&
          event.time_zone === plan.time_zone
        ) {
          plans.splice(index, 1);
          keep.add(event.prompt_id);
        } else {
          event.cancelled_at = now.toISOString();
          event.dirty = event.armed;
        }
      }
      for (const plan of plans) {
        const event: Reminder = {
          ...plan,
          prompt_id: randomUUID(),
          questionnaire_version: currentQuestionnaire().version,
          dirty: true,
          armed: false
        };
        events.push(event);
        keep.add(event.prompt_id);
      }
      // Persist identifiers before handing them to the OS. On restart reconcile by identifier.
      const next = {
        ...state,
        preferences,
        events: events.filter((event) => event.armed || keep.has(event.prompt_id))
      };
      if (edit || events.length || state.preferences.enabled)
        await setupStep("storage", () => saveReminders(next));
      this.state = next;
      for (const id of scheduled)
        if (!keep.has(id)) await setupStep("schedule", () => this.driver.cancel(id));
      let changed = false;
      try {
        for (const event of next.events) {
          if (!keep.has(event.prompt_id) || scheduled.has(event.prompt_id)) continue;
          if (instant(event) <= this.now().getTime()) continue;
          await setupStep("schedule", () => this.driver.schedule(event));
          event.armed = true;
          changed = true;
        }
      } finally {
        if (changed) await setupStep("storage", () => saveReminders(next));
      }
      this.publish(allowed ? "ready" : requested ? "denied" : "off");
      if (enrolled && (allowed || next.events.some(pendingSync))) this.send();
    });

  // A tap is not evidence of when the OS delivered a notification.
  open = (id: string) =>
    this.change(async () => {
      const event = this.find(id);
      if (!event || !this.state?.preferences.enabled || event.finished) return null;
      if (instant(event) > this.now().getTime() && !event.delivered_at) return null;
      return { promptId: id, questionnaireVersion: event.questionnaire_version };
    });

  private find(id: string) {
    if (!this.enrolled) return;
    return this.state?.events.find(
      (event) => event.prompt_id === id && event.armed && !event.cancelled_at
    );
  }

  record = (id: string, kind: "started_at" | "delivered_at" | "finished", value?: string) =>
    this.change(async () => {
      const event = this.find(id);
      if (!event || !this.state || event[kind]) return;
      if (kind === "finished") event.finished = true;
      else {
        if (!value || !Number.isFinite(Date.parse(value))) return;
        event[kind] = value;
        event.dirty = true;
      }
      await saveReminders(this.state);
      if (event.dirty) this.send();
    });

  private send() {
    if (!this.state || !this.active || !this.enrolled) return;
    if (this.request) {
      this.syncingAgain = true;
      return;
    }
    clearTimeout(this.retry);
    const batch = this.state.events.filter(pendingSync).slice(0, 100).map(promptEvent);
    const request = new AbortController();
    this.request = request;
    const timer = setTimeout(() => request.abort(), 10_000);
    void syncPrompts(this.state.deviceId, batch, request.signal)
      .then(
        (receipt) =>
          this.change(async () => {
            if (!this.state || !this.enrolled || request.signal.aborted) return;
            const submitted = new Map(
              batch.map((event) => [event.prompt_id, JSON.stringify(event)])
            );
            const conflicts = new Set(receipt.conflicts.filter((id) => submitted.has(id)));
            for (const item of this.state.events) {
              if (conflicts.has(item.prompt_id)) {
                // This identifier belongs to a different schedule. Never open it or
                // attach later local observations to the server's record.
                item.cancelled_at ??= this.now().toISOString();
                item.dirty = false;
              } else if (submitted.get(item.prompt_id) === JSON.stringify(promptEvent(item))) {
                item.dirty = false;
              }
            }
            if (batch.length) await saveReminders(this.state);
            this.failures = 0;
            if (conflicts.size) {
              this.publish("error");
              for (const id of conflicts) await this.driver.cancel(id);
            } else if (this.view.status === "syncPending")
              this.publish(this.state.preferences.enabled ? "ready" : "off");
            if (this.state.events.some(pendingSync)) this.syncingAgain = true;
          }),
        () => {
          if (!this.active || !this.enrolled) return;
          if (this.view.status === "ready") this.publish("syncPending");
          const delay = [5_000, 30_000, 120_000][this.failures++];
          if (delay) this.retry = setTimeout(() => this.send(), delay);
        }
      )
      .catch(() => this.publish("error"))
      .finally(() => {
        clearTimeout(timer);
        this.request = undefined;
        if (this.syncingAgain) {
          this.syncingAgain = false;
          this.send();
        }
      });
  }
}
