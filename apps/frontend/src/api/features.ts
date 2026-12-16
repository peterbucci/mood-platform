import type { FeatureDeleteResponse, FeatureListResponse, FeatureRecord } from "../types/features";
import type { MoodCategory, MoodLabel } from "../types/mood";
import { apiDelete, apiGet, apiPost } from "./client";
import { createApiError } from "./errors";

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function pickString(value: unknown): string | null {
  return typeof value === "string" && value.trim().length > 0 ? value.trim() : null;
}

function isMoodCategory(value: string): value is MoodCategory {
  return value === "energized" || value === "calm" || value === "stressed" || value === "tired";
}

function toFeatureMoodLabel(payload: unknown): FeatureRecord["label"] {
  if (payload === undefined) {
    return undefined;
  }
  if (payload === null) {
    return null;
  }
  if (!isRecord(payload)) {
    return { category: null, emotion: null };
  }

  const category = pickString(payload.category);
  const emotion =
    pickString(payload.emotion) ??
    pickString(payload.emotionWord) ??
    pickString(payload.emotion_word);

  return {
    category,
    emotion
  };
}

function toStrictMoodLabel(payload: unknown): MoodLabel | null {
  const label = toFeatureMoodLabel(payload);
  if (!label) {
    return null;
  }

  const normalizedCategory = pickString(label.category)?.toLowerCase();
  const emotion = pickString(label.emotion);
  if (!normalizedCategory || !isMoodCategory(normalizedCategory) || !emotion) {
    return null;
  }

  return {
    category: normalizedCategory,
    emotion
  };
}

function toFeatureRecord(payload: unknown): FeatureRecord | null {
  if (!isRecord(payload)) {
    return null;
  }
  const data = isRecord(payload.data) ? payload.data : null;
  if (
    typeof payload.id !== "string" ||
    typeof payload.userId !== "string" ||
    typeof payload.createdAt !== "number" ||
    typeof payload.source !== "string" ||
    data === null
  ) {
    return null;
  }
  return {
    id: payload.id,
    userId: payload.userId,
    createdAt: payload.createdAt,
    source: payload.source,
    data,
    label: toFeatureMoodLabel(payload.label ?? payload.moodLabel ?? payload.mood_label),
    summaryMetadata: isRecord(payload.summaryMetadata)
      ? payload.summaryMetadata
      : isRecord(payload.summary_metadata)
        ? payload.summary_metadata
        : null,
    extractorVersion:
      typeof payload.extractorVersion === "string" ? payload.extractorVersion : null,
    windowStart: typeof payload.windowStart === "string" ? payload.windowStart : null,
    windowEnd: typeof payload.windowEnd === "string" ? payload.windowEnd : null,
    sourceTimezone: typeof payload.sourceTimezone === "string" ? payload.sourceTimezone : null
  };
}

export async function getLatestFeature(): Promise<FeatureRecord | null> {
  const payload = await apiGet<unknown>("/features/latest", { allow404: true });
  if (payload === null) {
    return null;
  }

  const record = toFeatureRecord(payload);
  if (!record) {
    throw createApiError({ message: "Invalid latest feature payload." });
  }
  return record;
}

export async function getFeatureById(id: string, signal?: AbortSignal): Promise<FeatureRecord> {
  // Old links are untrusted. Keep them on a single record, away from /features/latest.
  if (!id || id === "latest" || id === "." || id === ".." || /[/\\]/.test(id)) {
    throw createApiError({ message: "Invalid reading link.", status: 404 });
  }
  const payload = await apiGet<unknown>(`/features/${encodeURIComponent(id)}`, { signal });

  const record = toFeatureRecord(payload);
  if (!record || record.id !== id) {
    throw createApiError({ message: "Invalid feature payload." });
  }
  return record;
}

export async function getFeatures(
  limit = 20,
  offset = 0,
  signal?: AbortSignal
): Promise<FeatureRecord[]> {
  const query = new URLSearchParams({
    limit: String(limit),
    offset: String(offset)
  });
  const payload = await apiGet<Partial<FeatureListResponse>>(`/features?${query.toString()}`, {
    signal
  });
  if (!payload || !Array.isArray(payload.items)) {
    throw createApiError({ message: "Invalid feature list payload." });
  }

  return payload.items
    .map((item) => toFeatureRecord(item))
    .filter((item): item is FeatureRecord => item !== null);
}

export async function deleteFeature(featureId: string): Promise<FeatureDeleteResponse> {
  const payload = await apiDelete<Partial<FeatureDeleteResponse>>(`/features/${featureId}`);
  if (!payload || typeof payload.id !== "string") {
    throw createApiError({ message: "Invalid delete feature payload." });
  }
  return { id: payload.id };
}

export async function setFeatureLabel(
  featureId: string,
  category: MoodCategory,
  emotion: string
): Promise<MoodLabel> {
  const payload = await apiPost<unknown>("/labels", {
    category,
    emotionWord: emotion,
    featureId
  });

  const fromFeatureRecord = toFeatureRecord(payload);
  const fromFeatureLabel = fromFeatureRecord ? toStrictMoodLabel(fromFeatureRecord.label) : null;
  if (fromFeatureLabel) {
    return fromFeatureLabel;
  }

  if (isRecord(payload)) {
    const fromLabelField = toStrictMoodLabel(payload.label);
    if (fromLabelField) {
      return fromLabelField;
    }
  }

  const fromDirectPayload = toStrictMoodLabel(payload);
  if (fromDirectPayload) {
    return fromDirectPayload;
  }

  throw createApiError({ message: "Invalid set feature label payload." });
}
