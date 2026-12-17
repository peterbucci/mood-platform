import { useCallback, useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import { getWatchCoverage, type DiarySummary, type SummaryDays } from "../../api/diarySummary";
import { useDiaryResource } from "../../hooks/useDiaryResource";
import { colors, radius, spacing, typography } from "../../theme";
import AppButton from "../ui/AppButton";
import AppCard from "../ui/AppCard";
import Icon, { IconBadge } from "../ui/Icon";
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
            : "We couldn't load watch readings."}
        </InfoText>
        <AppButton variant="outline" label="Try again" onPress={retry} />
      </>
    );
  if (!data) return <InfoText>Loading watch readings…</InfoText>;
  if (!data.total) return <InfoText>No check-ins with rating questions in this period.</InfoText>;

  return (
    <>
      {signals.map(([key, label]) => (
        <View
          key={key}
          style={styles.signal}
          accessible
          accessibilityLabel={`${label}, ${data[key]} of ${data.total} ${data.total === 1 ? "check-in" : "check-ins"}`}
        >
          <View style={styles.count}>
            <Text style={styles.label}>{label}</Text>
            <Text style={styles.value}>
              {data[key]} of {data.total}
            </Text>
          </View>
          <View style={styles.track} aria-hidden>
            <View style={[styles.fill, { width: `${(data[key] / data.total) * 100}%` }]} />
          </View>
        </View>
      ))}
      {data.pending > 0 && (
        <InfoText tone="helper">
          Still processing {data.pending} {data.pending === 1 ? "check-in" : "check-ins"}.
        </InfoText>
      )}
      <InfoText tone="helper">
        We count check-ins with rating questions and exclude readings synced later.
      </InfoText>
    </>
  );
}

export default function WatchCoveragePanel(props: Props) {
  const [expanded, setExpanded] = useState(false);
  return (
    <AppCard style={styles.card}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="Watch readings"
        accessibilityHint="See how often your watch had readings available at check-in"
        accessibilityState={{ expanded }}
        onPress={() => setExpanded(!expanded)}
        style={({ pressed }) => [styles.row, pressed && styles.pressed]}
      >
        <IconBadge name="watch" tone="blue" />
        <View style={styles.heading}>
          <Text style={styles.title}>Watch readings</Text>
          <Text style={styles.subtitle}>Available at check-in</Text>
        </View>
        <View style={expanded && styles.open}>
          <Icon name="chevron-down" color={colors.textMuted} />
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
  row: { flexDirection: "row", alignItems: "center", paddingVertical: spacing.md, gap: spacing.md },
  pressed: { opacity: 0.7 },
  heading: { flex: 1, minWidth: 0, gap: 2 },
  title: { ...typography.cardTitle, color: colors.textPrimary },
  subtitle: { ...typography.helper, color: colors.textMuted },
  open: { transform: [{ rotate: "180deg" }] },
  details: {
    gap: spacing.lg,
    paddingVertical: spacing.lg,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.border
  },
  signal: { gap: spacing.xs },
  count: {
    flexDirection: "row",
    flexWrap: "wrap",
    justifyContent: "space-between",
    alignItems: "center",
    gap: spacing.xxs
  },
  label: { ...typography.body, color: colors.textPrimary, flexShrink: 1 },
  value: {
    ...typography.bodyStrong,
    color: colors.skyText,
    fontVariant: ["tabular-nums"],
    flexShrink: 1
  },
  track: { height: 6, backgroundColor: colors.skySurface, borderRadius: radius.pill },
  fill: { height: "100%", backgroundColor: colors.skyText, borderRadius: radius.pill }
});
