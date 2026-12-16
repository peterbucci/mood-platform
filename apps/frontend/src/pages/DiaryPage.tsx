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
import Icon, { IconBadge } from "../components/ui/Icon";
import InfoText from "../components/ui/InfoText";
import { useDiaryResource } from "../hooks/useDiaryResource";
import { usePendingCheckIns } from "../hooks/usePendingCheckIns";
import type { RootStackParamList } from "../router/AppRouter";
import { colors, radius, spacing, typography } from "../theme";
import type { DiaryEntry } from "../types/diary";
import { checkInTime, diaryDays, entryTitle } from "../utils/diaryFormatting";

type Props = NativeStackScreenProps<RootStackParamList, "Diary">;
const pageSize = 15;

function EntryRow({ entry, onPress }: { entry: DiaryEntry; onPress: () => void }) {
  const hour = new Date(entry.observed_at).getHours();
  const night = hour < 5 || hour >= 18;
  const title = entryTitle(entry, true);
  const time = checkInTime(entry.observed_at);
  const legacy = entry.schema_version === 0;
  const status = legacy ? "Legacy entry" : entry.complete ? "Sent · Complete" : "Sent · Partial";
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`${title}, ${time}, ${status}${entry.revision > 1 ? ", edited" : ""}`}
      accessibilityHint="View diary entry"
      onPress={onPress}
      style={({ pressed }) => [styles.row, pressed && styles.pressed]}
    >
      <IconBadge
        name={night ? "moon" : hour < 10 ? "sunrise" : "sun"}
        tone={night ? "purple" : hour < 10 ? "peach" : "blue"}
      />
      <View style={styles.summary}>
        <Text style={styles.title}>{title}</Text>
        <Text style={styles.time}>
          {time}
          {legacy ? " · Legacy entry" : ""}
        </Text>
      </View>
      <Icon name="chevron-right" size={18} color={colors.textMuted} />
    </Pressable>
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
      {storageError && (
        <InfoText tone="danger">
          Could not access pending check-ins. Unlock your device and reopen the app.
        </InfoText>
      )}
      {needsAccess || pending.some((item) => item.status === "access") ? (
        <AppCard>
          <Text accessibilityRole="header" style={styles.day}>
            Connect your diary
          </Text>
          <InfoText>
            Verify your owner key in Settings to read and save check-ins. No wearable is required.
          </InfoText>
          <AppButton
            label="Open Settings"
            onPress={() => navigation.navigate("Settings", { access: true })}
          />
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
        diaryDays(history).map(({ key, items, day, date }) => (
          <View key={key} style={styles.section}>
            <View style={styles.sectionHeader}>
              <Text accessibilityRole="header" style={styles.day}>
                {day}
              </Text>
              <Text style={styles.time}>{date}</Text>
            </View>
            <View style={styles.group}>
              {items.map((item, i) => (
                <View key={item.id} style={i ? styles.divider : undefined}>
                  <EntryRow
                    entry={item}
                    onPress={() => navigation.navigate("DiaryEntry", { id: item.id })}
                  />
                </View>
              ))}
            </View>
          </View>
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
  page: { gap: spacing.xl },
  section: { gap: spacing.sm },
  sectionHeader: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    flexWrap: "wrap",
    gap: spacing.xs,
    paddingHorizontal: spacing.xxs
  },
  day: { ...typography.sectionTitle, color: colors.textPrimary },
  group: {
    backgroundColor: colors.surface,
    borderRadius: radius.lg,
    paddingHorizontal: spacing.lg
  },
  divider: { borderTopColor: colors.border, borderTopWidth: StyleSheet.hairlineWidth },
  row: { flexDirection: "row", alignItems: "center", gap: spacing.md, paddingVertical: spacing.lg },
  pressed: { opacity: 0.65 },
  summary: { flex: 1, gap: spacing.xxs },
  title: { ...typography.cardTitle, color: colors.textPrimary },
  time: { ...typography.helper, color: colors.textMuted }
});
