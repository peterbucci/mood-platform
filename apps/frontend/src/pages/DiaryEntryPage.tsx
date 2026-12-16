import { useCallback, useRef, useState } from "react";
import { useFocusEffect } from "@react-navigation/native";
import type { NativeStackScreenProps } from "@react-navigation/native-stack";
import { Pressable, StyleSheet, Text, View } from "react-native";

import { deleteEntry, getEntry } from "../api/diary";
import CheckInForm from "../components/diary/CheckInForm";
import EntryReadings from "../components/features/EntryReadings";
import ErrorState from "../components/states/ErrorState";
import LoadingState from "../components/states/LoadingState";
import AppButton from "../components/ui/AppButton";
import AppCard from "../components/ui/AppCard";
import Icon, { IconBadge } from "../components/ui/Icon";
import InfoText from "../components/ui/InfoText";
import { useDiaryResource } from "../hooks/useDiaryResource";
import type { RootStackParamList } from "../router/AppRouter";
import { colors, spacing, typography } from "../theme";
import { checkInTime, checkInType, entryTitle, recordedTime } from "../utils/diaryFormatting";
import { questionnaireFor } from "../utils/questionnaire";

type Props = NativeStackScreenProps<RootStackParamList, "DiaryEntry">;

export default function DiaryEntryPage({ navigation, route }: Props) {
  const { id } = route.params;
  const {
    data: entry,
    setData,
    failed,
    needsAccess,
    retry
  } = useDiaryResource(useCallback((signal: AbortSignal) => getEntry(id, signal), [id]));
  const [editing, setEditing] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [technical, setTechnical] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteFailed, setDeleteFailed] = useState(false);
  const removal = useRef<AbortController | undefined>(undefined);

  useFocusEffect(
    useCallback(() => {
      setEditing(false);
      setExpanded(false);
      setTechnical(false);
      setConfirm(false);
      setDeleting(false);
      setDeleteFailed(false);
      return () => {
        removal.current?.abort();
        removal.current = undefined;
      };
    }, [id])
  );

  async function remove() {
    if (removal.current) return;
    removal.current = new AbortController();
    const { signal } = removal.current;
    setDeleting(true);
    setDeleteFailed(false);
    try {
      await deleteEntry(id, signal);
      if (!signal.aborted) navigation.popTo("Diary");
    } catch {
      if (!signal.aborted) {
        setDeleteFailed(true);
        setDeleting(false);
        removal.current = undefined;
      }
    }
  }

  if (needsAccess)
    return (
      <AppCard>
        <InfoText>Verify your owner key in Settings to read this entry.</InfoText>
        <AppButton
          label="Open Settings"
          onPress={() => navigation.navigate("Settings", { access: true })}
        />
      </AppCard>
    );
  if (failed)
    return (
      <>
        <ErrorState message="Could not load this entry. It may have been deleted." />
        <AppButton label="Retry" onPress={retry} />
      </>
    );
  if (!entry) return <LoadingState message="Loading entry…" />;
  const legacy = entry.schema_version === 0;
  const definition = legacy ? undefined : questionnaireFor(entry.questionnaire_version);
  if (editing && definition)
    return (
      <CheckInForm
        definition={definition}
        entry={entry}
        onCancel={() => setEditing(false)}
        onSaved={(saved) => {
          setData(saved);
          setEditing(false);
        }}
      />
    );

  const date = new Date(entry.observed_at).toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
    year: "numeric"
  });
  const longList = !legacy && entry.emotions.length > 2;
  const answered = definition?.questions.filter(({ key }) => entry[key] !== null).length;
  return (
    <View style={styles.page}>
      <View style={styles.heading}>
        <Text accessibilityRole="header" style={styles.title}>
          {longList ? checkInType(entry) : entryTitle(entry)}
        </Text>
        <InfoText tone="muted">
          {date} · {checkInTime(entry.observed_at)}
        </InfoText>
      </View>
      {longList && <InfoText>{entryTitle(entry)}</InfoText>}
      {entry.note ? <InfoText>{entry.note}</InfoText> : null}
      {legacy ? (
        <InfoText tone="muted">
          This older entry was saved before the four ratings were introduced.
        </InfoText>
      ) : !definition ? (
        <InfoText>
          This app doesn't have the original questionnaire. Update the app to view or correct these
          ratings.
        </InfoText>
      ) : (
        <AppCard style={styles.group}>
          {definition.questions.map(({ key, title, anchors }, index) => {
            const score = entry[key];
            const answer = score ? anchors[score - 1] : "Unanswered";
            return (
              <View
                key={key}
                style={[styles.row, index > 0 && styles.divider]}
                accessible
                accessibilityLabel={
                  score ? `${title}, ${score} of 7, ${answer}` : `${title}, Unanswered`
                }
              >
                <View style={styles.description}>
                  <Text style={styles.label}>{title}</Text>
                  <InfoText tone="helper">{answer}</InfoText>
                </View>
                {score ? <Text style={styles.score}>{score} / 7</Text> : null}
              </View>
            );
          })}
        </AppCard>
      )}
      {!legacy && <EntryReadings key={entry.id} entry={entry} />}
      <AppCard style={styles.group}>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Entry details"
          accessibilityState={{ expanded }}
          style={styles.row}
          onPress={() => {
            setExpanded(!expanded);
            setTechnical(false);
          }}
        >
          <IconBadge name="info" tone="blue" />
          <Text style={[styles.label, styles.description]}>Entry details</Text>
          <View style={expanded ? styles.open : undefined}>
            <Icon name="chevron-down" color={colors.textMuted} size={18} />
          </View>
        </Pressable>
        {expanded && (
          <View style={styles.details}>
            <InfoText>
              {checkInType(entry)}
              {definition
                ? ` · ${answered} of ${definition.questions.length} questions answered`
                : ""}
            </InfoText>
            {definition?.contexts.map(({ key, title }) =>
              entry[key] ? (
                <InfoText key={key}>
                  {title} · {entry[key]}
                </InfoText>
              ) : null
            )}
            <InfoText>Recorded {recordedTime(entry)}</InfoText>
            <Pressable
              accessibilityRole="button"
              accessibilityState={{ expanded: technical }}
              onPress={() => setTechnical(!technical)}
              style={styles.action}
            >
              <Text style={styles.correct}>Technical details</Text>
              <View style={technical ? styles.open : undefined}>
                <Icon name="chevron-down" size={16} />
              </View>
            </Pressable>
            {technical && (
              <>
                <InfoText tone="helper">Timestamp · {entry.observed_at}</InfoText>
                {entry.time_zone && (
                  <InfoText tone="helper">Original time zone · {entry.time_zone}</InfoText>
                )}
                {entry.questionnaire_version && !legacy && (
                  <InfoText tone="helper">Questionnaire {entry.questionnaire_version}</InfoText>
                )}
                {!legacy && <InfoText tone="helper">Revision {entry.revision}</InfoText>}
              </>
            )}
          </View>
        )}
      </AppCard>
      {!legacy && !confirm && (
        <View style={styles.actions}>
          {definition && (
            <Pressable
              accessibilityRole="button"
              style={styles.action}
              onPress={() => setEditing(true)}
            >
              <Icon name="edit" size={18} color={colors.primary} />
              <Text style={styles.correct}>Correct entry</Text>
            </Pressable>
          )}
          <Pressable
            accessibilityRole="button"
            style={styles.action}
            onPress={() => setConfirm(true)}
          >
            <Icon name="trash" size={18} color={colors.dangerText} />
            <Text style={styles.remove}>Delete entry</Text>
          </Pressable>
        </View>
      )}
      {confirm && (
        <AppCard tone="danger">
          <InfoText tone="danger">Permanently delete this entry and its revisions?</InfoText>
          {deleteFailed && (
            <InfoText tone="danger">Could not confirm deletion. Check your diary.</InfoText>
          )}
          <AppButton
            label="Delete permanently"
            variant="danger"
            isLoading={deleting}
            onPress={remove}
          />
          <AppButton
            label="Keep entry"
            variant="outline"
            disabled={deleting}
            onPress={() => {
              setConfirm(false);
              setDeleteFailed(false);
            }}
          />
        </AppCard>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  page: { gap: spacing.lg },
  heading: { gap: spacing.xxs },
  title: { ...typography.title, color: colors.textPrimary },
  group: { paddingVertical: 0, gap: 0 },
  row: { flexDirection: "row", alignItems: "center", gap: spacing.md, paddingVertical: spacing.md },
  divider: { borderTopColor: colors.border, borderTopWidth: StyleSheet.hairlineWidth },
  description: { flex: 1, gap: spacing.xxs },
  label: { ...typography.cardTitle, color: colors.textPrimary },
  score: { ...typography.cardTitle, color: colors.primary, fontVariant: ["tabular-nums"] },
  open: { transform: [{ rotate: "180deg" }] },
  details: { gap: spacing.sm, paddingBottom: spacing.lg },
  actions: {
    flexDirection: "row",
    flexWrap: "wrap",
    justifyContent: "space-between",
    gap: spacing.sm
  },
  action: { minHeight: 44, flexDirection: "row", alignItems: "center", gap: spacing.xs },
  correct: { ...typography.bodyStrong, color: colors.primary, flexShrink: 1 },
  remove: { ...typography.bodyStrong, color: colors.dangerText, flexShrink: 1 }
});
