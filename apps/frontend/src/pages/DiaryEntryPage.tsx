import { useCallback, useRef, useState } from "react";
import { useFocusEffect } from "@react-navigation/native";
import type { NativeStackScreenProps } from "@react-navigation/native-stack";
import { StyleSheet, Text, View } from "react-native";

import { deleteEntry, getEntry } from "../api/diary";
import CheckInForm from "../components/diary/CheckInForm";
import ErrorState from "../components/states/ErrorState";
import LoadingState from "../components/states/LoadingState";
import AppButton from "../components/ui/AppButton";
import AppCard from "../components/ui/AppCard";
import InfoText from "../components/ui/InfoText";
import SectionHeader from "../components/ui/SectionHeader";
import { useDiaryResource } from "../hooks/useDiaryResource";
import type { RootStackParamList } from "../router/AppRouter";
import { colors, spacing, typography } from "../theme";
import { questionnaireFor } from "../utils/questionnaire";

type Props = NativeStackScreenProps<RootStackParamList, "DiaryEntry">;

export default function DiaryEntryPage({ navigation, route }: Props) {
  const { id } = route.params;
  const {
    data: entry,
    setData,
    failed,
    retry
  } = useDiaryResource(useCallback((signal: AbortSignal) => getEntry(id, signal), [id]));
  const [editing, setEditing] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteFailed, setDeleteFailed] = useState(false);
  const removal = useRef<AbortController | undefined>(undefined);

  useFocusEffect(
    useCallback(() => {
      setEditing(false);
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

  return (
    <View style={styles.page}>
      <SectionHeader
        title={legacy ? "Legacy entry" : "Diary entry"}
        subtitle={new Date(entry.observed_at).toLocaleString()}
      />
      <AppCard>
        {legacy ? (
          <InfoText>
            {entry.label_category_key} · {entry.label_emotion}
          </InfoText>
        ) : !definition ? (
          <InfoText>
            This app doesn't have the original questionnaire. Update the app to view or correct
            these ratings.
          </InfoText>
        ) : (
          <>
            <InfoText tone="helper">
              {entry.source === "prompt"
                ? "Prompted"
                : entry.source === "retrospective"
                  ? "Retrospective"
                  : "Personal"}
              {entry.complete ? " · Complete" : " · Partial"} · Revision {entry.revision}
            </InfoText>
            <InfoText tone="helper">Questionnaire {definition.version}</InfoText>
            {definition.questions.map(({ key, title, anchors }) => {
              const score = entry[key];
              return (
                <View key={key}>
                  <Text style={styles.title}>{title}</Text>
                  <InfoText>
                    {score ? `${score} / 7 · ${anchors[score - 1]}` : "Unanswered"}
                  </InfoText>
                </View>
              );
            })}
            {entry.emotions.length > 0 && <InfoText>{entry.emotions.join(", ")}</InfoText>}
            {definition.contexts.map(({ key, title }) =>
              entry[key] ? (
                <InfoText key={key}>
                  {title} · {entry[key]}
                </InfoText>
              ) : null
            )}
          </>
        )}
        {entry.note ? <InfoText>{entry.note}</InfoText> : null}
      </AppCard>
      <AppButton label="View diary" onPress={() => navigation.popTo("Diary")} />
      {!legacy && !confirm && (
        <>
          {definition && (
            <AppButton label="Correct entry" variant="outline" onPress={() => setEditing(true)} />
          )}
          <AppButton label="Delete entry" variant="outline" onPress={() => setConfirm(true)} />
        </>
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
  page: { gap: spacing.md },
  title: { ...typography.cardTitle, color: colors.textPrimary }
});
