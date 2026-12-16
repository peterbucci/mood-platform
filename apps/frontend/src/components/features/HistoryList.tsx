import { useNavigation } from "@react-navigation/native";
import type { NativeStackNavigationProp } from "@react-navigation/native-stack";
import { useCallback, useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import { getFeatures } from "../../api/features";
import { getRequests } from "../../api/requests";
import { useDiaryResource } from "../../hooks/useDiaryResource";
import type { RootStackParamList } from "../../router/AppRouter";
import { colors, spacing, typography } from "../../theme";
import type { FeatureRecord } from "../../types/features";
import type { FeatureRequestRecord } from "../../types/requests";
import { formatTimestamp } from "../../utils/featureFormatting";
import { formatFeatureSource } from "../../utils/featureHistoryFormatting";
import EmptyState from "../states/EmptyState";
import ErrorState from "../states/ErrorState";
import LoadingState from "../states/LoadingState";
import AppButton from "../ui/AppButton";
import AppCard from "../ui/AppCard";
import Icon from "../ui/Icon";
import InfoText from "../ui/InfoText";
import ArchivedMood from "./ArchivedMood";

const PAGE_SIZE = 20;
const statuses = { pending: "Unfinished", fulfilled: "Completed", canceled: "Canceled" };
type HistoryRecord = FeatureRecord | FeatureRequestRecord;

function HistoryRow({ item }: { item: HistoryRecord }) {
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const id = "status" in item ? item.featureId : item.id;
  const date = formatTimestamp(item.createdAt);
  const source = formatFeatureSource(item.source);
  const subtitle = "status" in item ? `${statuses[item.status]} · ${source}` : source;
  const content = (
    <View style={styles.summary}>
      <Text style={styles.date}>{date}</Text>
      <InfoText tone="helper">{subtitle}</InfoText>
      <ArchivedMood label={item.label} />
    </View>
  );

  if (!id) return <View style={styles.row}>{content}</View>;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityHint="Opens the saved reading"
      onPress={() => navigation.navigate("FeatureDetail", { id })}
      style={({ pressed }) => [styles.row, pressed && styles.pressed]}
    >
      {content}
      <Icon name="chevron-right" />
    </Pressable>
  );
}

export default function HistoryList({ kind }: { kind: "requests" | "readings" }) {
  const [offset, setOffset] = useState(0);
  // Fetch one extra record to find the last page without querying the retired queue.
  const read = useCallback(
    (signal: AbortSignal): Promise<HistoryRecord[]> => {
      const load = kind === "requests" ? getRequests : getFeatures;
      return load(PAGE_SIZE + 1, offset, signal);
    },
    [kind, offset]
  );
  const { data, failed, needsAccess, retry } = useDiaryResource(read);

  if (failed) {
    return (
      <View style={styles.container}>
        <ErrorState
          message={
            needsAccess
              ? "Check your owner key in Settings to see your history."
              : `We couldn't load your past ${kind}. Check your connection and try again.`
          }
        />
        <AppButton label="Try again" onPress={retry} variant="outline" />
      </View>
    );
  }
  if (!data) return <LoadingState message={`Loading past ${kind}…`} />;

  const unique = new Map(data.slice(0, PAGE_SIZE).map((item) => [item.id, item]));
  const records = [...unique.values()].sort((a, b) => b.createdAt - a.createdAt);

  return (
    <View style={styles.container}>
      {records.length ? (
        <>
          <InfoText tone="muted">
            {kind === "requests"
              ? "These requests are from an earlier version of the app. Unfinished requests won’t run again."
              : "You can view these readings from an earlier version of the app. Mood labels have no score and don’t count as check-ins."}
          </InfoText>
          <AppCard style={styles.list}>
            {records.map((item, index) => (
              <View key={item.id} style={index ? styles.divider : undefined}>
                <HistoryRow item={item} />
              </View>
            ))}
          </AppCard>
        </>
      ) : (
        <EmptyState message={`No past ${kind} to show.`} />
      )}
      {offset > 0 ? (
        <AppButton
          label={`Newer ${kind}`}
          onPress={() => setOffset(offset - PAGE_SIZE)}
          variant="outline"
        />
      ) : null}
      {data.length > PAGE_SIZE ? (
        <AppButton
          label={`Older ${kind}`}
          onPress={() => setOffset(offset + PAGE_SIZE)}
          variant="outline"
        />
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  container: { gap: spacing.md },
  list: { gap: 0, paddingVertical: 0 },
  divider: { borderTopColor: colors.border, borderTopWidth: StyleSheet.hairlineWidth },
  row: {
    alignItems: "center",
    flexDirection: "row",
    gap: spacing.sm,
    paddingVertical: spacing.md
  },
  summary: { flex: 1, gap: spacing.xxs },
  date: { ...typography.bodyStrong, color: colors.textPrimary },
  pressed: { opacity: 0.65 }
});
