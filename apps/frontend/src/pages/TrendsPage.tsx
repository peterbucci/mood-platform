import { useCallback, useState } from "react";
import type { NativeStackScreenProps } from "@react-navigation/native-stack";
import { Pressable, StyleSheet, Text, View } from "react-native";

import { getDiary } from "../api/diary";
import LoadingState from "../components/states/LoadingState";
import AppButton from "../components/ui/AppButton";
import AppCard from "../components/ui/AppCard";
import Icon, { IconBadge } from "../components/ui/Icon";
import InfoText from "../components/ui/InfoText";
import { useDiaryResource } from "../hooks/useDiaryResource";
import { usePendingCheckIns } from "../hooks/usePendingCheckIns";
import type { RootStackParamList } from "../router/AppRouter";
import { colors, radius, spacing, typography } from "../theme";
import type { DiaryEntry, Dimension } from "../types/diary";
import { checkInTime } from "../utils/diaryFormatting";
import { currentQuestionnaire } from "../utils/questionnaire";

type Props = NativeStackScreenProps<RootStackParamList, "Dashboard">;
const questionnaire = currentQuestionnaire();
const limit = 7;

function describe(entry: DiaryEntry, key: Dimension) {
  const date = new Date(entry.observed_at).toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
    year: "numeric"
  });
  const value = entry[key];
  return `${date}, ${checkInTime(entry.observed_at)} · ${value === null ? "Skipped" : value + " of 7"}`;
}

function RatingPlot({ entries, metric }: { entries: DiaryEntry[]; metric: Dimension }) {
  return (
    <View
      accessible
      accessibilityRole="image"
      accessibilityLabel={entries.map((entry) => describe(entry, metric)).join(". ")}
    >
      <View style={styles.chart}>
        {[7, 5, 3, 1].map((level) => (
          <View key={level} style={[styles.line, { bottom: `${((level - 1) / 6) * 100}%` }]}>
            <Text maxFontSizeMultiplier={1.5} style={styles.tick}>
              {level}
            </Text>
            <View style={styles.guide} />
          </View>
        ))}
        {entries.map((entry) => {
          const value = entry[metric];
          return (
            <View key={entry.id} style={styles.column}>
              {value !== null && (
                <View style={[styles.dot, { bottom: `${((value - 1) / 6) * 100}%` }]} />
              )}
            </View>
          );
        })}
      </View>
      <View style={styles.values}>
        {entries.map((entry) => (
          <Text key={entry.id} style={styles.value} maxFontSizeMultiplier={1.5}>
            {entry[metric] ?? "—"}
          </Text>
        ))}
      </View>
      <View style={[styles.axis, entries.length === 1 && styles.single]}>
        {entries.length > 1 && <Text style={styles.caption}>Oldest</Text>}
        <Text style={styles.caption}>Newest</Text>
      </View>
    </View>
  );
}

export default function TrendsPage({ navigation }: Props) {
  const { syncVersion, entries: pending } = usePendingCheckIns();
  const { data, failed, needsAccess, retry } = useDiaryResource(
    useCallback((signal: AbortSignal) => getDiary(0, limit, signal), [syncVersion])
  );
  const [question, setQuestion] = useState(questionnaire.questions[0]);
  const [choosing, setChoosing] = useState(false);
  const [showList, setShowList] = useState(false);
  const [showHelp, setShowHelp] = useState(false);

  if (failed)
    return (
      <AppCard>
        <InfoText>
          {needsAccess
            ? "Set up diary access to see your ratings."
            : "We couldn’t load your ratings. You can still check in."}
        </InfoText>
        <AppButton
          label={needsAccess ? "Open diary access" : "Try again"}
          onPress={needsAccess ? () => navigation.navigate("Settings", { access: true }) : retry}
        />
      </AppCard>
    );
  if (!data) return <LoadingState message="Loading your ratings…" />;

  // Use the actual observations, never an average of older mood labels or a guess for a skipped rating.
  const recent = data
    .filter(
      (entry) => entry.schema_version === 1 && entry.questionnaire_version === questionnaire.version
    )
    .reverse();
  if (!recent.length)
    return (
      <AppCard>
        <IconBadge name="trends" />
        <Text style={styles.title}>No recent ratings yet</Text>
        <InfoText>
          {pending.length
            ? "Your ratings will appear here once your check-ins sync."
            : data.length
              ? "Older entries use different questions. Your next check-in with a rating will show up here."
              : "Use Check in to record how you feel. Your ratings will appear here once they sync."}
        </InfoText>
      </AppCard>
    );
  const hasRating = recent.some((entry) => entry[question.key] !== null);
  return (
    <>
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
          Recent check-ins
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
            You skipped this question in your recent check-ins. Choose another rating above.
          </InfoText>
        )}
        <Pressable
          style={[styles.row, styles.border]}
          accessibilityRole="button"
          accessibilityState={{ expanded: showList }}
          onPress={() => setShowList(!showList)}
        >
          <Text style={styles.action}>View check-ins</Text>
          <View style={showList && styles.open}>
            <Icon name="chevron-down" />
          </View>
        </Pressable>
        {showList &&
          recent.map((entry) => (
            <Pressable
              key={entry.id}
              accessibilityRole="button"
              onPress={() => navigation.navigate("DiaryEntry", { id: entry.id })}
              style={[styles.row, styles.border]}
            >
              <Text style={styles.choice}>{describe(entry, question.key)}</Text>
              <Icon name="chevron-right" size={18} />
            </Pressable>
          ))}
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
              We look at your {limit} most recent synced diary entries and show only check-ins that
              used the current questions. Each space represents one check-in, regardless of how much
              time passed.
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
  chart: {
    height: 162,
    marginVertical: spacing.xl,
    flexDirection: "row",
    paddingLeft: spacing.xxl
  },
  line: {
    position: "absolute",
    left: 0,
    right: 0,
    flexDirection: "row",
    height: 32,
    marginBottom: -16,
    alignItems: "center"
  },
  tick: { ...typography.helper, width: spacing.xxl, color: colors.textMuted },
  guide: { backgroundColor: colors.border, height: 1, flex: 1 },
  column: { flex: 1, alignItems: "center" },
  dot: {
    position: "absolute",
    width: 13,
    height: 13,
    marginBottom: -6.5,
    borderRadius: radius.pill,
    backgroundColor: colors.primary
  },
  values: { marginLeft: spacing.xxl, flexDirection: "row" },
  value: { ...typography.bodyStrong, color: colors.primary, textAlign: "center", flex: 1 },
  axis: {
    marginLeft: spacing.xxl,
    marginTop: spacing.xs,
    flexDirection: "row",
    justifyContent: "space-between"
  },
  single: { justifyContent: "center" },
  caption: { ...typography.helper, color: colors.textMuted }
});
