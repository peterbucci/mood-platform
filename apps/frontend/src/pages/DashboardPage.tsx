import { useCallback, useMemo, useState } from "react";
import type { NativeStackScreenProps } from "@react-navigation/native-stack";
import { Pressable, StyleSheet, Text, View } from "react-native";

import { getDiarySummary, type SummaryDays } from "../api/diarySummary";
import RatingDays from "../components/diary/RatingDays";
import RatingChart from "../components/diary/RatingChart";
import TrendEntries from "../components/diary/TrendEntries";
import WatchCoveragePanel from "../components/diary/WatchCoveragePanel";
import LoadingState from "../components/states/LoadingState";
import AppButton from "../components/ui/AppButton";
import AppCard from "../components/ui/AppCard";
import { IconBadge } from "../components/ui/Icon";
import InfoText from "../components/ui/InfoText";
import { useDiaryResource } from "../hooks/useDiaryResource";
import { usePendingCheckIns } from "../hooks/usePendingCheckIns";
import type { RootStackParamList } from "../router/AppRouter";
import { colors, radius, spacing, typography } from "../theme";
import { diaryCoverage } from "../utils/dashboardAnalytics";

type Props = NativeStackScreenProps<RootStackParamList, "Dashboard">;

function RangePicker({ days, select }: { days: SummaryDays; select: (days: SummaryDays) => void }) {
  return (
    <View style={styles.ranges}>
      {([7, 14, 30] as const).map((length) => (
        <Pressable
          key={length}
          accessibilityRole="button"
          accessibilityLabel={`Last ${length} days`}
          accessibilityState={{ selected: days === length }}
          onPress={() => select(length)}
          style={({ pressed }) => [
            styles.range,
            days === length && styles.selected,
            pressed && styles.pressed
          ]}
        >
          <Text style={[styles.rangeLabel, days === length && styles.selectedLabel]}>
            {length} days
          </Text>
        </Pressable>
      ))}
    </View>
  );
}

export default function DashboardPage({ navigation }: Props) {
  const { syncVersion, entries: pending } = usePendingCheckIns();
  const [days, setDays] = useState<SummaryDays>(7);
  const [selected, setSelected] = useState(0);
  const [focusedId, setFocusedId] = useState<string>();
  const [visible, setVisible] = useState(0);

  const { data, failed, needsAccess, retry } = useDiaryResource(
    useCallback((signal: AbortSignal) => getDiarySummary(days, signal), [days, syncVersion]),
    "onResume"
  );
  const coverage = useMemo(() => data && diaryCoverage(data), [data]);
  const picker = (
    <RangePicker
      days={days}
      select={(next) => {
        if (next === days) return;
        setFocusedId(undefined);
        setVisible(0);
        setDays(next);
      }}
    />
  );

  if (failed)
    return (
      <>
        {picker}
        <AppCard>
          <InfoText>
            {needsAccess
              ? "Set up diary access to see your ratings."
              : "We couldn't load your ratings. You can still check in."}
          </InfoText>
          {pending.length > 0 && !needsAccess && (
            <InfoText>
              Check-ins waiting to sync are saved on this device. See Diary for details.
            </InfoText>
          )}
          <AppButton
            label={needsAccess ? "Open diary access" : "Try again"}
            onPress={needsAccess ? () => navigation.navigate("Settings", { access: true }) : retry}
          />
        </AppCard>
      </>
    );
  if (!data || !coverage || coverage.totalDays !== days)
    return (
      <>
        {picker}
        <LoadingState message="Loading your ratings." />
      </>
    );

  const { current, questions, categories, period, activeDays } = coverage;
  const question = questions[selected];
  const { rows } = data;
  const hasOlder = current.length !== rows.length;
  const openEntry = (id: string) => navigation.navigate("DiaryEntry", { id });
  return (
    <>
      {picker}
      {pending.length > 0 && (
        <InfoText tone="helper">
          Ratings appear here once your check-ins sync. See Diary for pending entries.
        </InfoText>
      )}
      {current.length > 0 ? (
        <RatingChart
          entries={current}
          questions={questions}
          selected={selected}
          onChoose={(index) => {
            if (index !== selected) {
              setSelected(index);
              setFocusedId(undefined);
            }
          }}
          focusedId={focusedId}
          onFocus={setFocusedId}
          onOpen={openEntry}
        />
      ) : (
        <AppCard>
          <IconBadge name="trends" />
          <Text style={styles.title}>No ratings in the last {days} days</Text>
          {!pending.length && !hasOlder && (
            <InfoText>
              Use Check in to record how you feel. Your ratings will appear here once they sync.
            </InfoText>
          )}
        </AppCard>
      )}

      <AppCard style={styles.timeline}>
        <RatingDays
          title={question.title}
          days={question.days}
          period={period}
          activeDays={activeDays}
        />
        {hasOlder && (
          <View style={styles.older}>
            <InfoText tone="helper">
              Older entries use different questions. You can open them below. Only current questions
              count toward the chart and timeline.
            </InfoText>
            {categories.length > 0 && (
              <Text style={styles.label}>
                {categories.map(([label, count]) => `${label} (${count})`).join(" · ")}
              </Text>
            )}
          </View>
        )}
        {rows.length > 0 && (
          <TrendEntries
            rows={rows}
            metric={question.key}
            title={question.title}
            visible={visible}
            setVisible={setVisible}
            onOpen={openEntry}
          />
        )}
      </AppCard>
      {rows.some((row) => row.schema_version === 1) && (
        <WatchCoveragePanel summary={data} days={days} />
      )}
    </>
  );
}

const styles = StyleSheet.create({
  label: { ...typography.cardTitle, flexShrink: 1, color: colors.textPrimary },
  title: { ...typography.sectionTitle, flexShrink: 1, color: colors.textPrimary },
  timeline: { paddingVertical: 0, gap: 0 },
  older: { gap: spacing.xs, paddingBottom: spacing.md },
  pressed: { opacity: 0.7 },
  ranges: {
    flexDirection: "row",
    backgroundColor: colors.surface,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.border,
    padding: spacing.xxs,
    borderRadius: radius.md
  },
  range: {
    flex: 1,
    minHeight: 44,
    justifyContent: "center",
    borderRadius: radius.md - spacing.xxs
  },
  selected: { backgroundColor: colors.primary },
  rangeLabel: { ...typography.bodyStrong, textAlign: "center", color: colors.textSecondary },
  selectedLabel: { color: colors.inverseText }
});
