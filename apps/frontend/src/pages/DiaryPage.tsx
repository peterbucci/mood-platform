import { useCallback, useState } from "react";
import type { NativeStackScreenProps } from "@react-navigation/native-stack";
import { Pressable, StyleSheet, Text, View } from "react-native";

import { getDiary } from "../api/diary";
import PendingCheckIns from "../components/diary/PendingCheckIns";
import EmptyState from "../components/states/EmptyState";
import ErrorState from "../components/states/ErrorState";
import LoadingState from "../components/states/LoadingState";
import AppButton from "../components/ui/AppButton";
import AppCard from "../components/ui/AppCard";
import InfoText from "../components/ui/InfoText";
import SectionHeader from "../components/ui/SectionHeader";
import { useDiaryResource } from "../hooks/useDiaryResource";
import { usePendingCheckIns } from "../hooks/usePendingCheckIns";
import type { RootStackParamList } from "../router/AppRouter";
import { colors, spacing, typography } from "../theme";
import type { DiaryEntry } from "../types/diary";
import { questionnaireFor } from "../utils/questionnaire";

type Props = NativeStackScreenProps<RootStackParamList, "Diary">;
const pageSize = 15;

function summary(entry: DiaryEntry) {
  if (entry.schema_version === 0) {
    return [entry.label_category_key, entry.label_emotion].filter(Boolean).join(" · ");
  }
  const definition = questionnaireFor(entry.questionnaire_version);
  if (!definition) return "Update the app to view these ratings.";
  return (
    definition.questions
      .filter(({ key }) => entry[key] !== null)
      .map(({ key, title }) => `${title} ${entry[key]}`)
      .join(" · ") || "No ratings"
  );
}

export default function DiaryPage({ navigation }: Props) {
  const [offset, setOffset] = useState(0);
  const { entries, storageError, syncVersion, retryEntry, deleteEntry } = usePendingCheckIns();
  const { data, failed, needsAccess, retry } = useDiaryResource(
    useCallback(
      (signal: AbortSignal) => getDiary(offset, pageSize + 1, signal),
      [offset, syncVersion]
    )
  );
  // A lost acknowledgment can leave a local copy of an entry already visible in history.
  const history = data?.slice(0, pageSize);
  const sent = new Set(history?.map((item) => item.client_event_id));
  const pending = entries.filter(
    (item) => !sent.has(item.eventId) || (item.status !== "pending" && item.status !== "sending")
  );
  return (
    <View style={styles.page}>
      <SectionHeader
        title="Diary"
        subtitle={
          pending.length ? "Check-ins waiting to sync appear first" : "Your check-ins, newest first"
        }
      />
      {storageError && (
        <InfoText tone="danger">
          Could not access pending check-ins. Unlock your device and reopen the app.
        </InfoText>
      )}
      {needsAccess || pending.some((item) => item.status === "access") ? (
        <AppCard>
          <Text accessibilityRole="header" style={styles.date}>
            Connect your diary
          </Text>
          <InfoText>
            Verify your owner key in Settings to read and save check-ins. No wearable is required.
          </InfoText>
          <AppButton label="Open Settings" onPress={() => navigation.navigate("Settings")} />
        </AppCard>
      ) : null}
      <PendingCheckIns entries={pending} retryEntry={retryEntry} deleteEntry={deleteEntry} />
      {needsAccess ? null : failed ? (
        <>
          <ErrorState message="Could not load sent entries." />
          <AppButton label="Retry" onPress={retry} />
        </>
      ) : !history ? (
        <LoadingState message="Loading your diary…" />
      ) : history.length === 0 && (offset > 0 || (!pending.length && !storageError)) ? (
        <EmptyState message={offset ? "No older entries." : "Use Check in to start your diary."} />
      ) : (
        history.map((item) => (
          <Pressable
            key={item.id}
            accessibilityRole="button"
            accessibilityHint="View diary entry"
            onPress={() => navigation.navigate("DiaryEntry", { id: item.id })}
          >
            <AppCard>
              <Text style={styles.date}>{new Date(item.observed_at).toLocaleString()}</Text>
              <InfoText>{summary(item)}</InfoText>
              <InfoText tone="helper">
                {item.schema_version === 0
                  ? "Legacy entry"
                  : item.complete
                    ? "Sent · Complete"
                    : "Sent · Partial"}
                {item.revision > 1 ? " · Edited" : ""}
              </InfoText>
            </AppCard>
          </Pressable>
        ))
      )}
      {data && data.length > pageSize && (
        <AppButton
          label="Older entries"
          variant="outline"
          onPress={() => setOffset(offset + pageSize)}
        />
      )}
      {offset > 0 && (
        <AppButton
          label="Newer entries"
          variant="outline"
          onPress={() => setOffset(offset - pageSize)}
        />
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  page: { gap: spacing.md },
  date: { ...typography.cardTitle, color: colors.textPrimary }
});
