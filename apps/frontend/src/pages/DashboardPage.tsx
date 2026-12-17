import { useCallback, useMemo, useState } from "react";
import type { NativeStackScreenProps } from "@react-navigation/native-stack";
import { Pressable, StyleSheet, Text, View } from "react-native";

import { getDiarySummary, type SummaryDays } from "../api/diarySummary";
import RatingDays from "../components/diary/RatingDays";
import RatingPlot, { describe } from "../components/diary/RatingPlot";
import WatchCoveragePanel from "../components/diary/WatchCoveragePanel";
import LoadingState from "../components/states/LoadingState";
import AppButton from "../components/ui/AppButton";
import AppCard from "../components/ui/AppCard";
import Icon, { IconBadge } from "../components/ui/Icon";
import InfoText from "../components/ui/InfoText";
import { useDiaryResource } from "../hooks/useDiaryResource";
import { usePendingCheckIns } from "../hooks/usePendingCheckIns";
import type { RootStackParamList } from "../router/AppRouter";
import { colors, radius, spacing, typography } from "../theme";
import { diaryCoverage, usesCurrentQuestions } from "../utils/dashboardAnalytics";
import { checkInType } from "../utils/diaryFormatting";

type Props = NativeStackScreenProps<RootStackParamList, "Dashboard">;
const listSize = 20;
const ratingCount = (count: number) => `${count} ${count === 1 ? "rating" : "ratings"}`;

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
          style={[styles.range, days === length && styles.selected]}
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
  const [choosing, setChoosing] = useState(false);
  const [visible, setVisible] = useState(0);
  const [showHelp, setShowHelp] = useState(false);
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
        setChoosing(false);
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
  return (
    <>
      {picker}
      <Text accessibilityLiveRegion="polite" style={styles.period}>
        {period} · Check-ins on {activeDays} of {days} days
      </Text>
      {pending.length > 0 && (
        <InfoText tone="helper">
          Ratings appear here once your check-ins sync. See Diary for pending entries.
        </InfoText>
      )}
      <AppCard>
        {current.length ? (
          <>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel={`Rating to show, ${question.title}`}
              accessibilityValue={{ text: `${ratingCount(question.count)}, scale of 1 to 7` }}
              accessibilityState={{ expanded: choosing }}
              onPress={() => setChoosing(!choosing)}
              style={styles.row}
            >
              <View style={styles.fill}>
                <Text style={styles.title}>{question.title}</Text>
                <InfoText tone="helper">{ratingCount(question.count)} · 1–7 scale</InfoText>
              </View>
              <View style={choosing && styles.open}>
                <Icon name="chevron-down" />
              </View>
            </Pressable>
            {choosing &&
              questions.map((item, index) => (
                <Pressable
                  key={item.key}
                  accessibilityRole="radio"
                  accessibilityLabel={`${item.title}, ${ratingCount(item.count)}`}
                  accessibilityState={{ checked: index === selected }}
                  onPress={() => {
                    setSelected(index);
                    setChoosing(false);
                  }}
                  style={[styles.row, styles.border]}
                >
                  <View style={styles.fill}>
                    <Text style={styles.choice}>{item.title}</Text>
                    <InfoText tone="helper">{ratingCount(item.count)}</InfoText>
                  </View>
                  {index === selected && <Icon name="check" />}
                </Pressable>
              ))}
            <RatingDays days={question.days} title={question.title} />
            {question.count ? (
              <>
                <RatingPlot entries={current} metric={question.key} title={question.title} />
                <InfoText tone="helper">
                  Each dot is one rating.
                  {question.count < current.length
                    ? " A dash means you skipped this question."
                    : ""}
                </InfoText>
              </>
            ) : (
              <InfoText>
                You skipped this question in these check-ins. Choose another rating above.
              </InfoText>
            )}
          </>
        ) : (
          <>
            <IconBadge name="trends" />
            <Text style={styles.title}>No ratings in the last {days} days</Text>
            {!pending.length && !hasOlder && (
              <InfoText>
                Use Check in to record how you feel. Your ratings will appear here once they sync.
              </InfoText>
            )}
          </>
        )}
        {hasOlder && (
          <View style={styles.older}>
            <InfoText tone="helper">
              Older entries use different questions. They appear in the list but don't count toward
              the chart or its days.
            </InfoText>
            {categories.length > 0 && (
              <Text style={styles.label}>
                {categories.map(([label, count]) => `${label} (${count})`).join(" · ")}
              </Text>
            )}
          </View>
        )}
        {rows.length > 0 && (
          <Pressable
            style={[styles.row, styles.border]}
            accessibilityRole="button"
            accessibilityState={{ expanded: visible > 0 }}
            onPress={() => setVisible(visible ? 0 : listSize)}
          >
            <View style={styles.fill}>
              <Text style={styles.action}>View check-ins</Text>
              <InfoText tone="helper">
                {rows.length} synced {rows.length === 1 ? "check-in" : "check-ins"}
              </InfoText>
            </View>
            <View style={visible > 0 && styles.open}>
              <Icon name="chevron-down" />
            </View>
          </Pressable>
        )}
        {rows.slice(0, visible).map((entry) => (
          <Pressable
            key={entry.id}
            accessibilityRole="button"
            onPress={() => navigation.navigate("DiaryEntry", { id: entry.id })}
            style={[styles.row, styles.border]}
          >
            <View style={styles.fill}>
              <InfoText tone="helper">{checkInType(entry)}</InfoText>
              <Text style={styles.choice}>
                {usesCurrentQuestions(entry)
                  ? describe(entry, question.key)
                  : new Date(entry.observed_at).toLocaleString() + " · Older questions"}
              </Text>
            </View>
            <Icon name="chevron-right" size={18} />
          </Pressable>
        ))}
        {visible > 0 && visible < rows.length && (
          <AppButton
            label="Show more check-ins"
            variant="outline"
            onPress={() => setVisible(visible + listSize)}
          />
        )}
      </AppCard>
      {rows.some((row) => row.schema_version === 1) && (
        <WatchCoveragePanel summary={data} days={days} />
      )}
      {current.length > 0 && (
        <AppCard style={styles.menu}>
          <Pressable
            accessibilityRole="button"
            accessibilityState={{ expanded: showHelp }}
            onPress={() => setShowHelp(!showHelp)}
            style={styles.row}
          >
            <Icon name="help" />
            <Text style={[styles.label, styles.fill]}>About this rating</Text>
            <View style={showHelp && styles.open}>
              <Icon name="chevron-down" />
            </View>
          </Pressable>
          {showHelp && (
            <View style={styles.help}>
              <InfoText>{question.question}</InfoText>
              <InfoText>{question.hint}</InfoText>
              {[1, 4, 7].map((level) => (
                <InfoText key={level}>
                  {level} · {question.anchors[level - 1]}
                </InfoText>
              ))}
              <InfoText tone="helper">
                Dates follow your device's time zone and include today. Each bar represents one day,
                earliest first. One answer marks a day as rated. The chart shows individual synced
                answers, including personal, reminder and looking-back entries.
              </InfoText>
              <InfoText tone="helper">
                These counts describe your diary. Study eligibility is assessed separately.
              </InfoText>
            </View>
          )}
        </AppCard>
      )}
    </>
  );
}

const styles = StyleSheet.create({
  label: { ...typography.cardTitle, flexShrink: 1, color: colors.textPrimary },
  title: { ...typography.sectionTitle, flexShrink: 1, color: colors.textPrimary },
  choice: { ...typography.body, flexShrink: 1, color: colors.textSecondary },
  action: { ...typography.bodyStrong, flexShrink: 1, color: colors.primary },
  menu: { paddingVertical: 0, gap: 0 },
  row: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
    minHeight: 52,
    paddingVertical: spacing.sm
  },
  border: { borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: colors.border },
  fill: { flex: 1, minWidth: 0 },
  older: { gap: spacing.xs, paddingVertical: spacing.sm },
  period: { ...typography.bodyStrong, textAlign: "center", color: colors.textSecondary },
  help: { gap: spacing.sm, paddingBottom: spacing.lg },
  open: { transform: [{ rotate: "180deg" }] },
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
