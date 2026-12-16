import { useCallback, useRef, useState } from "react";
import { useFocusEffect } from "@react-navigation/native";
import { randomUUID } from "expo-crypto";
import { Pressable, StyleSheet, Text, View } from "react-native";

import { correctEntry, saveEntry, skipPrompt } from "../../api/diary";
import { isApiError } from "../../api/errors";
import { usePendingCheckIns } from "../../hooks/usePendingCheckIns";
import { useReminders } from "../../hooks/useReminders";
import { QueueFull } from "../../offline/storage";
import { colors, spacing, typography } from "../../theme";
import type { Answers, DiaryEntry, Submission } from "../../types/diary";
import { initialAnswers, type QuestionnaireDefinition } from "../../utils/questionnaire";
import AppButton from "../ui/AppButton";
import Questionnaire from "./Questionnaire";

type Props = {
  definition: QuestionnaireDefinition;
  entry?: DiaryEntry;
  promptId?: string;
  onSaved: (entry: DiaryEntry) => void;
  onQueued?: (eventId: string) => void;
  onSkipped?: () => void;
  onCancel: () => void;
  onOpenSettings?: () => void;
};

type Action = "save" | "skip";

export default function CheckInForm({
  definition,
  entry,
  promptId,
  onSaved,
  onQueued,
  onSkipped,
  onCancel,
  onOpenSettings
}: Props) {
  const { enqueue } = usePendingCheckIns();
  const reminders = useReminders();
  const [answers, setAnswers] = useState(() => initialAnswers(entry));
  const [busy, setBusy] = useState<Action | null>(null);
  const [retry, setRetry] = useState<Action | null>(null);
  const [error, setError] = useState("");
  const [needsAccess, setNeedsAccess] = useState(false);
  const start = useRef<{ observed_at: string; time_zone: string } | undefined>(undefined);
  const submission = useRef<Submission | undefined>(undefined);
  const request = useRef<AbortController | undefined>(undefined);
  const research = !!promptId || entry?.source === "prompt";
  const count = definition.questions.filter(({ key }) => answers[key] !== null).length;
  const hasContent = !!(
    count ||
    answers.emotions.length ||
    answers.activity ||
    answers.social ||
    answers.location ||
    answers.note?.trim()
  );
  const minimum = definition.personal_min_ratings;
  const canSave = research
    ? definition.required_ratings.every((key) => answers[key] !== null)
    : hasContent && count >= minimum;

  useFocusEffect(
    useCallback(() => {
      setBusy(null);
      return () => {
        request.current?.abort();
        request.current = undefined;
      };
    }, [])
  );

  function update(patch: Partial<Answers>) {
    if (request.current || retry) return;
    if (!entry && !start.current) {
      start.current = {
        observed_at: new Date().toISOString(),
        time_zone: Intl.DateTimeFormat().resolvedOptions().timeZone
      };
      if (promptId) reminders.started(promptId, start.current.observed_at);
    }
    setAnswers((previous) => ({ ...previous, ...patch }));
    setError("");
  }

  async function submit(action: Action) {
    if (request.current || (retry && retry !== action) || (action === "save" && !canSave)) return;
    request.current = new AbortController();
    const { signal } = request.current;
    setBusy(action);
    setError("");
    setNeedsAccess(false);
    setRetry(action);

    try {
      if (action === "skip" && promptId && onSkipped) {
        await skipPrompt(promptId, signal);
        reminders.finished(promptId);
        if (!signal.aborted) onSkipped();
        return;
      }

      let saved: DiaryEntry;
      const cleaned = { ...answers, note: answers.note?.trim() || null };
      if (entry) {
        saved = await correctEntry(entry, cleaned, signal);
      } else {
        if (!start.current?.time_zone) {
          setRetry(null);
          setError("Check your device time zone before starting a new check-in.");
          return;
        }
        // An ambiguous network failure may have committed. Retry exactly the same submission.
        submission.current ??= {
          ...cleaned,
          ...start.current,
          answered_at: new Date().toISOString(),
          client_event_id: randomUUID(),
          questionnaire_version: definition.version,
          ...(promptId
            ? { source: "prompt" as const, prompt_id: promptId }
            : { source: "personal" as const, prompt_id: null })
        };
        if (enqueue && onQueued) {
          await enqueue(submission.current);
          if (promptId) reminders.finished(promptId);
          if (!signal.aborted) onQueued(submission.current.client_event_id);
          return;
        }
        saved = await saveEntry(submission.current, signal);
        if (promptId) reminders.finished(promptId);
      }
      if (!signal.aborted) onSaved(saved);
    } catch (reason) {
      if (signal.aborted) return;
      if (isApiError(reason) && reason.status === 401) {
        setNeedsAccess(true);
        setError(reason.message);
      } else if (isApiError(reason) && reason.status === 422) {
        setRetry(null);
        submission.current = undefined;
        setError(reason.message);
      } else if (isApiError(reason) && reason.status === 409) {
        setError(
          "This entry has changed or the prompt was answered. Check your diary before retrying."
        );
      } else if (enqueue && onQueued && action === "save") {
        setError(
          reason instanceof QueueFull
            ? reason.message
            : "Could not confirm protected storage. Unlock your device and retry."
        );
      } else {
        setError("Could not confirm your check-in. Your answers are still here. Retry to confirm.");
      }
    } finally {
      if (!signal.aborted) {
        request.current = undefined;
        setBusy(null);
      }
    }
  }

  return (
    <View style={styles.form}>
      <View>
        <View style={styles.header}>
          <Text accessibilityRole="header" style={[styles.title, entry && typography.sectionTitle]}>
            {entry ? "Correct entry" : "Check in"}
          </Text>
          <Pressable
            accessibilityRole="button"
            disabled={!!busy}
            onPress={onCancel}
            style={styles.cancel}
          >
            <Text style={styles.cancelLabel}>Cancel</Text>
          </Pressable>
        </View>
        <Text style={styles.subtitle}>
          {entry
            ? "Correct how you felt at the original check-in."
            : research
              ? "Answer all four questions or skip this prompt."
              : minimum > 0
                ? `Choose at least ${minimum} ${minimum === 1 ? "rating" : "ratings"}.`
                : "Answer as many as you like. Tap again to clear."}
        </Text>
      </View>
      <Questionnaire
        definition={definition}
        answers={answers}
        disabled={!!busy || !!retry}
        onChange={update}
      />
      <Text accessibilityLiveRegion="polite" style={styles.count}>
        {count} of {definition.questions.length} answered
      </Text>
      {error ? (
        <Text accessibilityRole="alert" style={styles.error}>
          {error}
        </Text>
      ) : null}
      {needsAccess && onOpenSettings && (
        <AppButton label="Open Settings" onPress={onOpenSettings} />
      )}
      <AppButton
        label={
          retry === "save" && !busy ? "Retry save" : entry ? "Save correction" : "Save check-in"
        }
        disabled={!canSave || !!busy || retry === "skip"}
        isLoading={busy === "save"}
        onPress={() => submit("save")}
      />
      {promptId && (
        <AppButton
          variant="outline"
          label={retry === "skip" && !busy ? "Retry skip" : "Skip prompt"}
          disabled={!!busy || retry === "save"}
          isLoading={busy === "skip"}
          onPress={() => submit("skip")}
        />
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  form: { gap: spacing.md },
  header: { flexDirection: "row", alignItems: "center", gap: spacing.md },
  title: { ...typography.title, flex: 1, color: colors.textPrimary },
  cancel: { minHeight: 44, justifyContent: "center", paddingHorizontal: spacing.xxs },
  cancelLabel: { ...typography.button, color: colors.primary },
  subtitle: { ...typography.body, color: colors.textSecondary },
  count: { ...typography.helper, color: colors.textSecondary, textAlign: "center" },
  error: { ...typography.bodyStrong, color: colors.dangerText }
});
