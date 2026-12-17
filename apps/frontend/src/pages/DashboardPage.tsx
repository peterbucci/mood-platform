import { useCallback, useMemo, useState } from "react";
import type { NativeStackScreenProps } from "@react-navigation/native-stack";
import { Pressable, StyleSheet, Text, View } from "react-native";

import { getDiarySummary, type SummaryDays, type SummaryEntry } from "../api/diarySummary";
import RatingPlot, { describe } from "../components/diary/RatingPlot";
import LoadingState from "../components/states/LoadingState";
import AppButton from "../components/ui/AppButton";
import AppCard from "../components/ui/AppCard";
import Icon, { IconBadge } from "../components/ui/Icon";
import InfoText from "../components/ui/InfoText";
import { useDiaryResource } from "../hooks/useDiaryResource";
import { usePendingCheckIns } from "../hooks/usePendingCheckIns";
import type { RootStackParamList } from "../router/AppRouter";
import { colors, radius, spacing, typography } from "../theme";
import { currentQuestionnaire } from "../utils/questionnaire";

type Props = NativeStackScreenProps<RootStackParamList, "Dashboard">;
const questionnaire = currentQuestionnaire();
const listSize = 20;

function current(entry: SummaryEntry) {
  return entry.schema_version === 1 && entry.questionnaire_version === questionnaire.version;
}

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
  const [question, setQuestion] = useState(questionnaire.questions[0]);
  const [choosing, setChoosing] = useState(false);
  const [visible, setVisible] = useState(0);
  const [showHelp, setShowHelp] = useState(false);
  const { data, failed, needsAccess, retry } = useDiaryResource(
    useCallback((signal: AbortSignal) => getDiarySummary(days, signal), [days, syncVersion]),
    "onResume"
  );
  const recent = useMemo(() => data?.filter(current) ?? [], [data]);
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
          <AppButton
            label={needsAccess ? "Open diary access" : "Try again"}
            onPress={needsAccess ? () => navigation.navigate("Settings", { access: true }) : retry}
          />
        </AppCard>
      </>
    );
  if (!data)
    return (
      <>
        {picker}
        <LoadingState message="Loading your ratings." />
      </>
    );

  if (!recent.length)
    return (
      <>
        {picker}
        <AppCard>
          <IconBadge name="trends" />
          <Text style={styles.title}>No ratings in the last {days} days</Text>
          <InfoText>
            {pending.length
              ? "Your ratings will appear here once your check-ins sync."
              : data.length
                ? "Older entries use different questions. You can still find them in Diary."
                : "Use Check in to record how you feel. Your ratings will appear here once they sync."}
          </InfoText>
        </AppCard>
      </>
    );
  const hasRating = recent.some((entry) => entry[question.key] !== null);
  return (
    <>
      {picker}
      <Text style={styles.label}>What would you like to see?</Text>
      <AppCard style={styles.menu}>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={`Rating to show, ${question.title}`}
          accessibilityState={{ expanded: choosing }}
          onPress={() => setChoosing(!choosing)}
          style={styles.row}
        >
          <Text style={styles.title}>{question.title}</Text>
          <View style={choosing && styles.open}>
            <Icon name="chevron-down" />
          </View>
        </Pressable>
        {choosing &&
          questionnaire.questions.map((item) => (
            <Pressable
              key={item.key}
              accessibilityRole="radio"
              accessibilityState={{ checked: item === question }}
              onPress={() => {
                setQuestion(item);
                setChoosing(false);
              }}
              style={[styles.row, styles.border]}
            >
              <Text style={styles.choice}>{item.title}</Text>
              {item === question && <Icon name="check" />}
            </Pressable>
          ))}
      </AppCard>
      <AppCard>
        <Text accessibilityRole="header" style={styles.title}>
          {data.length} synced {data.length === 1 ? "check-in" : "check-ins"}
        </Text>
        {hasRating ? (
          <>
            <RatingPlot entries={recent} metric={question.key} />
            <InfoText tone="helper">
              Each dot is one rating.
              {recent.some((entry) => entry[question.key] === null)
                ? " A dash means you skipped this question."
                : ""}
            </InfoText>
          </>
        ) : (
          <InfoText>
            You skipped this question in these check-ins. Choose another rating above.
          </InfoText>
        )}
        {recent.length !== data.length && (
          <InfoText tone="helper">
            Check-ins with older questions are listed below and left off the chart.
          </InfoText>
        )}
        <Pressable
          style={[styles.row, styles.border]}
          accessibilityRole="button"
          accessibilityState={{ expanded: visible > 0 }}
          onPress={() => setVisible(visible ? 0 : listSize)}
        >
          <Text style={styles.action}>View check-ins</Text>
          <View style={visible > 0 && styles.open}>
            <Icon name="chevron-down" />
          </View>
        </Pressable>
        {data.slice(0, visible).map((entry) => (
          <Pressable
            key={entry.id}
            accessibilityRole="button"
            onPress={() => navigation.navigate("DiaryEntry", { id: entry.id })}
            style={[styles.row, styles.border]}
          >
            <Text style={styles.choice}>
              {current(entry)
                ? describe(entry, question.key)
                : new Date(entry.observed_at).toLocaleString() + " · Older questions"}
            </Text>
            <Icon name="chevron-right" size={18} />
          </Pressable>
        ))}
        {visible > 0 && visible < data.length && (
          <AppButton
            label="Show more check-ins"
            variant="outline"
            onPress={() => setVisible(visible + listSize)}
          />
        )}
      </AppCard>
      <AppCard style={styles.menu}>
        <Pressable
          accessibilityRole="button"
          accessibilityState={{ expanded: showHelp }}
          onPress={() => setShowHelp(!showHelp)}
          style={styles.row}
        >
          <Icon name="help" />
          <Text style={[styles.label, styles.helpTitle]}>About this rating</Text>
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
              The chart shows synced check-ins that used the current questions. Dates follow your
              device's time zone and include today. Check-ins run from left to right, earliest
              first. Tap "View check-ins" for exact times.
            </InfoText>
          </View>
        )}
      </AppCard>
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
  helpTitle: { flex: 1 },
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
