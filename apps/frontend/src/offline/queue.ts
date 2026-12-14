import { apiGet } from "../api/client";
import { saveEntry } from "../api/diary";
import { createApiError, isApiError } from "../api/errors";
import { readOwnerKey } from "../api/ownerKey";
import type { Submission } from "../types/diary";
import {
  insertPending,
  readQueue,
  QueueFull,
  removePending,
  updatePending,
  type PendingRecord
} from "./storage";

const backoff = [2_000, 5_000, 15_000, 30_000];
const timeoutMs = 10_000;
const probeInterval = 15_000;

export type PendingSummary = {
  eventId: string;
  observedAt: string;
  status: "pending" | "sending" | "retry" | "validation" | "access" | "conflict";
};

export type QueueSnapshot = {
  entries: readonly PendingSummary[];
  storageError: boolean;
  syncVersion: number;
  lastSent?: { eventId: string; entryId: string };
};

export const emptyQueue: QueueSnapshot = { entries: [], storageError: false, syncVersion: 0 };

type Flight = { eventId: string; controller: AbortController };
const idOf = (record: PendingRecord) => record.payload.client_event_id;

function rejection(error: unknown): PendingRecord["issue"] {
  const status = isApiError(error) ? error.status : undefined;
  if (status === 401 || status === 403) return "access";
  if (status === 409) return "conflict";
  if (status && status >= 400 && status < 500 && status !== 408 && status !== 429)
    return "validation";
  return "retry";
}

// Only storage transitions hold the lock. A slow network request must never prevent
// a second save or the removal of a queued check-in.
export class PendingQueue {
  private records: PendingRecord[] = [];
  private snapshot = emptyQueue;
  private listeners = new Set<() => void>();
  private tail = Promise.resolve();
  private active = false;
  private timer?: ReturnType<typeof setTimeout>;
  private flight?: Flight;
  private probeAt = 0;

  getSnapshot = () => this.snapshot;
  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };

  private publish(changes: Partial<QueueSnapshot> = {}) {
    const entries = this.records.map((record): PendingSummary => {
      const eventId = idOf(record);
      const issue = record.issue;
      return {
        eventId,
        observedAt: record.payload.observed_at,
        status:
          this.flight?.eventId === eventId
            ? "sending"
            : issue === "retry" && record.nextAttemptAt !== null
              ? "pending"
              : (issue ?? "pending")
      };
    });
    this.snapshot = { ...this.snapshot, entries, ...changes };
    this.listeners.forEach((listener) => listener());
  }

  private serialize(work: () => Promise<void>) {
    const task = this.tail.then(work);
    this.tail = task.catch((error: unknown) => {
      if (error instanceof QueueFull || (isApiError(error) && error.status === 401)) return;
      // A native write can fail after its index commit. Never replay stale memory.
      this.cancel();
      this.records = [];
      this.publish({ storageError: true });
    });
    return task;
  }

  private cancel() {
    clearTimeout(this.timer);
    this.flight?.controller.abort();
    this.flight = undefined;
  }

  pause = () => {
    this.active = false;
    this.cancel();
    this.records = [];
    this.publish({ lastSent: undefined });
  };

  resume = (verified = false) => {
    if (verified) this.cancel();
    this.active = true;
    this.probeAt = 0;
    return this.serialize(async () => {
      const records = (await readOwnerKey()) ? await readQueue() : [];
      if (!this.active) return;
      if (verified) {
        for (const record of records.filter((item) => item.issue === "access")) {
          Object.assign(record, { attempts: 0, issue: null, nextAttemptAt: 0 });
          await updatePending(record);
        }
      }
      if (!this.active) return;
      this.records = records;
      this.publish({ storageError: false });
      this.schedule();
    });
  };

  enqueue = (payload: Submission) =>
    this.serialize(async () => {
      if (!(await readOwnerKey())) {
        throw createApiError({
          status: 401,
          message: "Add your owner key in Settings to continue."
        });
      }
      const record = { payload, attempts: 0, nextAttemptAt: 0, issue: null };
      await insertPending(record);
      if (!this.active) return;
      if (this.snapshot.storageError) this.records = await readQueue();
      else if (!this.records.some((item) => idOf(item) === idOf(record))) this.records.push(record);
      this.publish({ storageError: false });
      this.schedule();
    });

  retryEntry = (eventId: string) =>
    this.serialize(async () => {
      const record = this.records.find((item) => idOf(item) === eventId);
      if (!record || this.flight?.eventId === eventId) return;
      Object.assign(record, { attempts: 0, nextAttemptAt: 0, issue: null });
      await updatePending(record);
      this.probeAt = 0;
      this.publish();
      this.schedule();
    });

  deleteEntry = (eventId: string) => {
    // A write-ahead update may still hold the lock when deletion is confirmed.
    if (this.flight?.eventId === eventId) this.cancel();
    return this.serialize(async () => {
      if (this.flight?.eventId === eventId) this.cancel();
      await removePending(eventId);
      this.records = this.records.filter((item) => idOf(item) !== eventId);
      this.publish();
      this.schedule();
    });
  };

  private schedule() {
    clearTimeout(this.timer);
    if (!this.active || this.flight || this.snapshot.storageError) return;
    const due = Math.min(...this.records.map((item) => item.nextAttemptAt ?? Infinity));
    if (!Number.isFinite(due)) return;
    const delay = Math.max(0, Math.max(due, this.probeAt) - Date.now());
    this.timer = setTimeout(
      () => {
        void this.serialize(() => this.start());
      },
      Math.min(delay, 60_000)
    );
  }

  private async start() {
    if (!this.active || this.flight || this.snapshot.storageError) return;
    const record = this.records.find(
      (item) => item.nextAttemptAt !== null && item.nextAttemptAt <= Date.now()
    );
    if (!record || this.probeAt > Date.now()) return this.schedule();
    const flight = { eventId: idOf(record), controller: new AbortController() };
    this.flight = flight;
    // When offline, probe the public API without credentials or answers. Long outages
    // shouldn't exhaust the bounded budget of actual submissions.
    if (this.probeAt) {
      void this.transmit(flight);
      return;
    }
    const delay = backoff[record.attempts];
    record.attempts++;
    record.issue = "retry";
    record.nextAttemptAt = delay === undefined ? null : Date.now() + delay;
    // Write ahead so a crash after the server commits can't reset the attempt budget.
    await updatePending(record);
    if (this.flight !== flight) return;
    this.publish();
    void this.transmit(flight, record.payload);
  }

  private async transmit(flight: Flight, payload?: Submission) {
    const { controller, eventId } = flight;
    const { signal } = controller;
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    let entryId: string | undefined;
    let issue: PendingRecord["issue"] = null;
    let offline = false;
    try {
      if (!payload) {
        await apiGet("/health/live", { signal, parseAs: "none" });
      } else {
        const saved = await saveEntry(payload, signal);
        if (!saved?.id || saved.client_event_id !== eventId) throw new Error("Missing receipt");
        entryId = saved.id;
      }
    } catch (error) {
      issue = rejection(error);
      offline = signal.aborted || !isApiError(error) || !error.status;
    } finally {
      clearTimeout(timer);
    }
    void this.serialize(async () => {
      if (this.flight !== flight) return;
      this.flight = undefined;
      const record = this.records.find((item) => idOf(item) === eventId);
      if (!payload) {
        this.probeAt = offline ? Date.now() + probeInterval : 0;
      } else if (entryId) {
        await removePending(eventId);
        this.records = this.records.filter((item) => idOf(item) !== eventId);
        this.publish({
          syncVersion: this.snapshot.syncVersion + 1,
          lastSent: { eventId, entryId }
        });
        return this.schedule();
      } else if (record && issue !== "retry") {
        record.issue = issue;
        record.nextAttemptAt = null;
        await updatePending(record);
      } else if (offline) {
        this.probeAt = Date.now() + backoff[0];
      }
      this.publish();
      this.schedule();
    });
  }
}
