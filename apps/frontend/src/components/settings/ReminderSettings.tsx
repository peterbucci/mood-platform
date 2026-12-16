import { useRef, useState } from "react";
import { Linking, Pressable, StyleSheet, Switch, Text, TextInput, View } from "react-native";

import { useReminders } from "../../hooks/useReminders";
import { ReminderSetupError } from "../../reminders/model";
import { type Preferences, validatePreferences } from "../../reminders/schedule";
import { colors, radius, spacing, typography } from "../../theme";
import AppButton from "../ui/AppButton";
import InfoText from "../ui/InfoText";
import SettingsSection from "./SettingsSection";

const notices = {
  off: "Off",
  ready: "On",
  denied: "Notifications are blocked. Allow them in your device settings, then save again.",
  unsupported: "Reminders are unavailable here. You can still check in manually.",
  error: "Could not confirm your schedule. Check notification access and try again.",
  syncPending: "Saved on this device. Reconnect to sync your reminder history.",
  loading: "Checking reminders..."
};

const failures = {
  channel:
    "Android couldn’t set up the Check-ins channel. Check notification settings and try again.",
  permission:
    "Couldn’t confirm notification access. Allow notifications in app settings and try again.",
  clock: "Couldn’t calculate reminder times. Check your device’s time zone and try again.",
  storage: "Couldn’t access protected reminder settings. Unlock your device and try again.",
  schedule:
    "Couldn’t update scheduled notifications on this device. Check notification settings and try again.",
  settings: "Open your device settings and allow notifications for this app, then try again.",
  other: "Could not save reminder changes. Please try again."
};

type RangeProps = {
  label: string;
  start: string;
  end: string;
  disabled: boolean;
  onChange: (field: "start" | "end", value: string) => void;
};

function TimeRange({ label, start, end, disabled, onChange }: RangeProps) {
  return (
    <View style={styles.row}>
      {(["start", "end"] as const).map((field) => (
        <View key={field} style={styles.field}>
          <Text style={styles.caption}>{field === "start" ? "Start" : "End"}</Text>
          <TextInput
            accessibilityLabel={`${label} ${field}`}
            accessibilityHint="Enter four digits in 24-hour time."
            editable={!disabled}
            keyboardType="number-pad"
            maxLength={5}
            onChangeText={(text) => {
              const digits = text.replace(/\D/g, "").slice(0, 4);
              onChange(
                field,
                digits.length > 2 ? digits.slice(0, 2) + ":" + digits.slice(2) : digits
              );
            }}
            placeholder="HH:mm"
            placeholderTextColor={colors.textMuted}
            selectTextOnFocus
            style={styles.input}
            value={field === "start" ? start : end}
          />
        </View>
      ))}
    </View>
  );
}

export default function ReminderSettings() {
  const { preferences, status, apply } = useReminders();
  const [draft, setDraft] = useState<Preferences | null>(null);
  const [saving, setSaving] = useState(false);
  const [failed, setFailed] = useState<keyof typeof failures | null>(null);
  const applying = useRef(false);
  const busy = saving || status === "loading";
  const validation = draft ? validatePreferences(draft) : null;
  const windows = preferences?.windows.filter((window) => window.enabled) ?? [];
  const summary =
    status === "ready" && preferences?.enabled
      ? windows.length === 1
        ? "Once a day"
        : `${windows.length} times a day`
      : notices[status];

  async function save(next: Preferences) {
    if (applying.current || busy) return;
    applying.current = true;
    setSaving(true);
    setFailed(null);
    try {
      await apply(next);
      setDraft(null);
    } catch (error) {
      setFailed(error instanceof ReminderSetupError ? error.step : "other");
    } finally {
      applying.current = false;
      setSaving(false);
    }
  }

  function changeWindow(index: number, patch: Partial<Preferences["windows"][number]>) {
    if (!draft || !preferences) return;
    const windows: Preferences["windows"] = [...draft.windows];
    // A hidden field with unfinished input must not block saving the other windows.
    windows[index] = {
      ...(patch.enabled === false ? preferences.windows[index] : windows[index]),
      ...patch
    };
    setDraft({ ...draft, windows });
  }

  return (
    <SettingsSection
      name="bell"
      tone="peach"
      title="Reminders"
      summary={
        failed
          ? "Could not save changes"
          : draft && status !== "denied"
            ? "Unsaved changes"
            : summary
      }
      warning={!!failed || status === "denied" || status === "error"}
      disabled={busy || status === "unsupported" || (!preferences && status !== "denied")}
    >
      {preferences && status !== "unsupported" && (
        <>
          {!draft &&
            (preferences.enabled ? (
              <>
                <InfoText>
                  One reminder at a random time in each window, in your local time zone.
                </InfoText>
                {preferences.windows.map(
                  (window, index) =>
                    window.enabled && (
                      <Text key={index} style={styles.message}>
                        Window {index + 1} · {window.start} to {window.end}
                      </Text>
                    )
                )}
                <InfoText tone="helper">
                  Quiet hours · {preferences.quietStart} to {preferences.quietEnd}
                </InfoText>
              </>
            ) : (
              <InfoText>Choose when to get a reminder. You can check in at any time.</InfoText>
            ))}
          <View style={styles.row}>
            <Pressable
              accessibilityRole="button"
              accessibilityState={{ expanded: !!draft, disabled: busy }}
              disabled={busy}
              style={styles.disclosure}
              onPress={() => {
                setFailed(null);
                setDraft(draft ? null : { ...preferences, enabled: true });
              }}
            >
              <Text style={styles.link}>
                {draft
                  ? "Cancel changes"
                  : preferences.enabled
                    ? "Edit schedule"
                    : "Set up reminders"}
              </Text>
            </Pressable>
            {preferences.enabled && (
              <AppButton
                label="Turn off reminders"
                variant="outline"
                disabled={busy}
                onPress={() => save({ ...preferences, enabled: false })}
              />
            )}
          </View>
          {draft && (
            <>
              <InfoText>
                Choose up to three windows in local time. Each gets one reminder at a random time
                outside quiet hours. Use 24-hour times, such as 08:30 and 17:00.
              </InfoText>
              {draft.windows.map((window, index) => {
                const label = `Window ${index + 1}`;
                return (
                  <View key={label}>
                    <View style={styles.toggle}>
                      <Text style={styles.label}>{label}</Text>
                      <Switch
                        accessibilityLabel={label}
                        accessibilityRole="switch"
                        accessibilityState={{ checked: window.enabled, disabled: busy }}
                        disabled={busy}
                        value={window.enabled}
                        onValueChange={(enabled) => changeWindow(index, { enabled })}
                      />
                    </View>
                    {window.enabled && (
                      <TimeRange
                        label={label}
                        start={window.start}
                        end={window.end}
                        disabled={busy}
                        onChange={(field, value) => changeWindow(index, { [field]: value })}
                      />
                    )}
                  </View>
                );
              })}
              <Text style={styles.label}>Quiet hours</Text>
              <TimeRange
                label="Quiet hours"
                start={draft.quietStart}
                end={draft.quietEnd}
                disabled={busy}
                onChange={(field, value) =>
                  setDraft({ ...draft, [field === "start" ? "quietStart" : "quietEnd"]: value })
                }
              />
              <InfoText tone="helper">
                Notifications keep your answers private. Your diary records reminder times,
                responses and missed check-ins. You can turn reminders off at any time.
              </InfoText>
              {validation && (
                <Text accessibilityRole="alert" style={styles.error}>
                  {validation}
                </Text>
              )}
              <AppButton
                label={preferences.enabled ? "Save schedule" : "Turn on reminders"}
                disabled={busy || !!validation}
                isLoading={saving}
                onPress={() => save(draft)}
              />
            </>
          )}
        </>
      )}
      {failed && (
        <Text accessibilityRole="alert" style={styles.error}>
          {failures[failed]}
        </Text>
      )}
      {(status === "denied" ||
        failed === "permission" ||
        failed === "channel" ||
        failed === "schedule") && (
        <AppButton
          label="Open app settings"
          variant="outline"
          disabled={busy}
          onPress={() => Linking.openSettings().catch(() => setFailed("settings"))}
        />
      )}
    </SettingsSection>
  );
}

const styles = StyleSheet.create({
  message: { ...typography.body, color: colors.textSecondary },
  row: { flexDirection: "row", flexWrap: "wrap", alignItems: "center", gap: spacing.md },
  disclosure: { minHeight: 44, justifyContent: "center" },
  link: { ...typography.button, color: colors.primaryStrong },
  toggle: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    minHeight: 44
  },
  label: { ...typography.bodyStrong, color: colors.textPrimary },
  field: { flexGrow: 1, flexBasis: 90, gap: spacing.xxs },
  caption: { ...typography.helper, color: colors.textSecondary },
  input: {
    ...typography.cardTitle,
    color: colors.textPrimary,
    borderColor: colors.borderStrong,
    borderWidth: 1,
    borderRadius: radius.sm,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    minHeight: 44
  },
  error: { ...typography.body, color: colors.dangerText }
});
