import { useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import type { usePendingCheckIns } from "../../hooks/usePendingCheckIns";
import { colors, spacing, typography } from "../../theme";
import AppButton from "../ui/AppButton";
import AppCard from "../ui/AppCard";
import Icon, { IconBadge } from "../ui/Icon";
import InfoText from "../ui/InfoText";

type Queue = ReturnType<typeof usePendingCheckIns>;
type Props = Pick<Queue, "entries" | "retryEntry" | "deleteEntry">;
type Summary = Queue["entries"][number];

const messages = {
  pending: "Waiting to sync",
  sending: "Sending…",
  retry: "Retry needed. Check your connection and try again.",
  validation: "The server rejected this check-in. Update the app and retry or delete this copy.",
  conflict: "This entry or prompt has changed. Check your sent entries before deleting this copy.",
  access: "Verify your owner key in Settings to resume sending."
};

function PendingCard({
  entry,
  retryEntry,
  deleteEntry
}: Omit<Props, "entries"> & { entry: Summary }) {
  const [confirm, setConfirm] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  const { status, eventId, observedAt } = entry;
  const waiting = status === "pending" || status === "sending";
  const showActions = !waiting || expanded || confirm;

  async function act(action: (id: string) => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setError(false);
    try {
      await action(eventId);
      setConfirm(false);
    } catch {
      setError(true);
    } finally {
      setBusy(false);
    }
  }

  const summary = (
    <View style={styles.row}>
      <IconBadge name="cloud-off" tone="peach" />
      <View style={styles.description}>
        <Text accessibilityLiveRegion="polite" style={styles.status}>
          {messages[status]}
        </Text>
        <Text style={styles.date}>{new Date(observedAt).toLocaleString()}</Text>
      </View>
      {waiting && !confirm && (
        <View style={showActions ? styles.open : undefined}>
          <Icon name="chevron-down" size={18} color={colors.textMuted} />
        </View>
      )}
    </View>
  );
  return (
    <AppCard tone={waiting ? "default" : "warning"}>
      {waiting && !confirm ? (
        <Pressable
          accessibilityRole="button"
          accessibilityState={{ expanded }}
          onPress={() => setExpanded(!expanded)}
        >
          {summary}
        </Pressable>
      ) : (
        summary
      )}
      {waiting && showActions && (
        <InfoText>
          Saved on this device. Keep the app open while you’re online to finish syncing.
        </InfoText>
      )}
      {error && <InfoText tone="danger">Could not update this copy. Try again.</InfoText>}
      {confirm ? (
        <>
          <InfoText>
            Delete this copy from your device and stop retries? Any entry already sent stays in your
            diary.
          </InfoText>
          <View style={styles.actions}>
            <AppButton
              label="Keep"
              variant="outline"
              disabled={busy}
              onPress={() => setConfirm(false)}
            />
            <AppButton
              label="Delete copy"
              variant="danger"
              disabled={busy}
              onPress={() => act(deleteEntry)}
            />
          </View>
        </>
      ) : showActions ? (
        <View style={styles.actions}>
          {(status === "pending" || status === "retry" || status === "validation") && (
            <AppButton label="Retry sync" disabled={busy} onPress={() => act(retryEntry)} />
          )}
          <AppButton
            label="Delete"
            variant="outline"
            disabled={busy}
            onPress={() => setConfirm(true)}
          />
        </View>
      ) : null}
    </AppCard>
  );
}

export default function PendingCheckIns({ entries, ...actions }: Props) {
  return entries.map((entry) => <PendingCard key={entry.eventId} entry={entry} {...actions} />);
}

const styles = StyleSheet.create({
  row: { flexDirection: "row", alignItems: "center", minHeight: 44, gap: spacing.md },
  open: { transform: [{ rotate: "180deg" }] },
  description: { flex: 1, gap: spacing.xxs },
  date: { ...typography.helper, color: colors.textMuted },
  status: { ...typography.bodyStrong, color: colors.warningText },
  actions: { flexDirection: "row", flexWrap: "wrap", gap: spacing.sm }
});
