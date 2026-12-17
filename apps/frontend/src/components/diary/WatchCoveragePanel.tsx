import { useCallback, useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import { getWatchCoverage, type DiarySummary, type SummaryDays } from "../../api/diarySummary";
import { useDiaryResource } from "../../hooks/useDiaryResource";
import { colors, spacing, typography } from "../../theme";
import AppButton from "../ui/AppButton";
import AppCard from "../ui/AppCard";
import Icon from "../ui/Icon";
import InfoText from "../ui/InfoText";

type Props = { summary: DiarySummary; days: SummaryDays };

const signals = [
  ["steps", "Steps"],
  ["heart_rate", "Heart rate"],
  ["sleep", "Sleep"]
] as const;

function WatchCounts({ summary, days }: Props) {
  const { start_date, end_date, time_zone } = summary;
  const { data, failed, retry, needsAccess } = useDiaryResource(
    useCallback(
      (signal: AbortSignal) => getWatchCoverage({ start_date, end_date, time_zone }, days, signal),
      [start_date, end_date, time_zone, days]
    ),
    "onResume"
  );

  if (failed)
    return (
      <>
        <InfoText>
          {needsAccess
            ? "Check your diary access in Settings to see watch readings."
            : "We couldn't load the watch counts."}
        </InfoText>
        <AppButton variant="outline" label="Try again" onPress={retry} />
      </>
    );
  if (!data) return <InfoText>Loading watch counts…</InfoText>;
  if (!data.total) return <InfoText>No check-ins with rating questions in this period.</InfoText>;

  return (
    <>
      <InfoText tone="helper">
        For each check-in with rating questions, we count readings available at the time. Readings
        synced later are excluded.
      </InfoText>
      {signals.map(([key, label]) => (
        <View
          key={key}
          style={styles.count}
          accessible
          accessibilityLabel={`${label}, ${data[key]} of ${data.total} ${data.total === 1 ? "check-in" : "check-ins"}`}
        >
          <InfoText>{label}</InfoText>
          <Text style={styles.value}>
            {data[key]} of {data.total}
          </Text>
        </View>
      ))}
      {data.pending > 0 && (
        <InfoText tone="helper">
          Still processing {data.pending} {data.pending === 1 ? "check-in" : "check-ins"}.
        </InfoText>
      )}
    </>
  );
}

export default function WatchCoveragePanel(props: Props) {
  const [expanded, setExpanded] = useState(false);
  return (
    <AppCard style={styles.card}>
      <Pressable
        accessibilityRole="button"
        accessibilityState={{ expanded }}
        onPress={() => setExpanded(!expanded)}
        style={styles.row}
      >
        <Icon name="watch" />
        <Text style={styles.title}>Watch readings</Text>
        <View style={expanded && styles.open}>
          <Icon name="chevron-down" />
        </View>
      </Pressable>
      {expanded && (
        <View style={styles.details}>
          <WatchCounts {...props} />
        </View>
      )}
    </AppCard>
  );
}

const styles = StyleSheet.create({
  card: { paddingVertical: 0, gap: 0 },
  row: { flexDirection: "row", alignItems: "center", minHeight: 52, gap: spacing.sm },
  title: { ...typography.cardTitle, flex: 1, color: colors.textPrimary },
  open: { transform: [{ rotate: "180deg" }] },
  details: { gap: spacing.sm, paddingBottom: spacing.lg },
  count: {
    flexDirection: "row",
    flexWrap: "wrap",
    justifyContent: "space-between",
    alignItems: "center",
    gap: spacing.xxs
  },
  value: { ...typography.bodyStrong, color: colors.primary }
});
