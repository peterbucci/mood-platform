import { useCallback, useRef, useState } from "react";
import { StyleSheet, Text, View } from "react-native";
import { useFocusEffect } from "@react-navigation/native";

import { isApiError } from "../../api/errors";
import { currentPilot, startPilot, stopPilot, type Pilot } from "../../api/pilot";
import { useDiaryResource } from "../../hooks/useDiaryResource";
import { useReminders } from "../../hooks/useReminders";
import type { Preferences } from "../../reminders/schedule";
import { colors, spacing, typography } from "../../theme";
import AppButton from "../ui/AppButton";
import InfoText from "../ui/InfoText";
import SettingsSection from "./SettingsSection";

function PilotPlan({ preferences, zone }: { preferences: Preferences; zone: string }) {
  return (
    <>
      <InfoText>
        Test a reminder on this phone first. Starting tomorrow, use your existing reminders for 14
        days. Aim for 10–15 seconds per check-in. You can skip any reminder. No wearable is needed.
      </InfoText>
      <InfoText>
        One random reminder per window in {zone}.{" "}
        {preferences.windows.map((w) => w.start + "–" + w.end).join(", ")}. Quiet hours run from{" "}
        {preferences.quietStart} to {preferences.quietEnd}.
      </InfoText>
      <InfoText>
        Your private server keeps your consent, app installation ID, schedule and reminder history
        to separate the pilot from future studies. The pilot uses your four ratings, response times
        and missed prompts. Diary notes stay out of the analysis. Only share summaries.
      </InfoText>
      <InfoText>
        Turn off reminders to pause prompts or stop the pilot here at any time. Your check-ins stay
        in Diary until you delete them. Joining this pilot does not enroll you in the main study.
      </InfoText>
    </>
  );
}

function pilotSummary(pilot: Pilot | null | undefined) {
  if (pilot === undefined) return "Checking pilot status…";
  if (pilot === null) return "Not enrolled";
  return {
    scheduled: "Scheduled",
    active: `Day ${pilot.elapsed_days + 1} of 14`,
    stopped: "Withdrawn",
    finished: "14 days complete"
  }[pilot.status];
}

function Progress({ pilot }: { pilot: Pilot }) {
  return (
    <>
      <InfoText tone="helper">
        Planned for {pilot.first_day} through {pilot.last_day} in {pilot.time_zone} ·{" "}
        {pilot.questionnaire_version}
      </InfoText>
      {pilot.status === "stopped" && (
        <InfoText>
          Pilot export is blocked. Your diary and reminder settings are unchanged.
        </InfoText>
      )}
      {(pilot.status === "finished" || (pilot.status === "active" && pilot.elapsed_days >= 6)) && (
        <>
          <Text style={styles.status}>Week {pilot.elapsed_days >= 13 ? 2 : 1} reflection</Text>
          <InfoText>
            How would you describe activation and energy when anxious but exhausted, or relaxed but
            energized? Which wording was confusing? Were reminders disruptive? Could you keep this
            schedule for eight weeks?
          </InfoText>
          <InfoText tone="helper">Keep your answers in a private offline note.</InfoText>
        </>
      )}
    </>
  );
}

export default function MeasurementPilot() {
  const { data: pilot, setData, failed, needsAccess, retry } = useDiaryResource(currentPilot);
  const { preferences, deviceId, status } = useReminders();
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const request = useRef<AbortController | null>(null);
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  const ongoing = pilot?.status === "active" || pilot?.status === "scheduled";
  const ready =
    status === "ready" &&
    deviceId &&
    preferences?.enabled &&
    preferences.windows.every((w) => w.enabled);

  useFocusEffect(
    useCallback(() => {
      setConfirm(false);
      setBusy(false);
      setError("");
      return () => {
        request.current?.abort();
        request.current = null;
      };
    }, [])
  );

  async function submit() {
    if (!confirm || request.current || pilot === undefined) return;
    const controller = new AbortController();
    request.current = controller;
    const { signal } = controller;
    setBusy(true);
    try {
      if (ongoing) {
        const result = await stopPilot(pilot.id, signal);
        if (!signal.aborted) setData(result);
      } else if (ready) {
        const result = await startPilot(deviceId, preferences, zone, signal);
        if (!signal.aborted) setData(result);
      }
    } catch (reason) {
      if (signal.aborted) return;
      if (isApiError(reason) && reason.status === 401) {
        setError("Verify your owner key in Diary access and refresh the pilot.");
      } else if (!ongoing && isApiError(reason) && reason.status === 409) {
        setError(
          "Could not start. Check that all three windows have synced, then refresh the pilot."
        );
      } else {
        setError(
          `Could not confirm ${ongoing ? "withdrawal" : "the start"}. Reconnect and refresh the pilot to check its status.`
        );
      }
    } finally {
      if (!signal.aborted) {
        request.current = null;
        setConfirm(false);
        setBusy(false);
      }
    }
  }

  function refresh() {
    setConfirm(false);
    setError("");
    retry();
  }

  return (
    <SettingsSection
      name="clipboard"
      tone="purple"
      title="Research study"
      summary={failed || error ? "Could not confirm pilot status" : pilotSummary(pilot)}
      warning={failed || !!error}
      disabled={busy || (!failed && pilot === undefined)}
      onCollapse={() => setConfirm(false)}
    >
      {failed || error ? (
        <>
          <Text accessibilityRole="alert" style={styles.error}>
            {error ||
              (needsAccess
                ? "Verify your owner key in Diary access to check the pilot."
                : "Could not check the pilot. Reconnect and try again.")}
          </Text>
          <AppButton label="Refresh pilot" variant="outline" onPress={refresh} />
        </>
      ) : pilot !== undefined ? (
        <>
          {pilot ? (
            <Progress pilot={pilot} />
          ) : (
            <InfoText>
              Try the four questions for two weeks to see how they fit your day. This pilot is
              optional.
            </InfoText>
          )}
          {ongoing ? (
            <InfoText tone={ready ? "helper" : "warning"}>
              {!ready ? "Check reminders on the original phone. " : ""}
              Open the app daily to sync. Pausing reminders, changing windows or traveling can
              affect results. The end date stays fixed.
            </InfoText>
          ) : !ready ? (
            <InfoText tone="helper">
              Enable all three check-in windows and sync reminders on your phone before starting.
            </InfoText>
          ) : null}
          {confirm && (ongoing || ready) ? (
            <>
              {ongoing ? (
                <InfoText>
                  Withdraw and block future pilot exports? Your diary and reminders will stay
                  unchanged.
                </InfoText>
              ) : (
                preferences && <PilotPlan preferences={preferences} zone={zone} />
              )}
              <AppButton
                label={ongoing ? "Confirm withdrawal" : "I agree, start tomorrow"}
                variant={ongoing ? "danger" : "primary"}
                onPress={() => void submit()}
                isLoading={busy}
              />
              <AppButton
                label="Cancel"
                variant="outline"
                disabled={busy}
                onPress={() => setConfirm(false)}
              />
            </>
          ) : (
            <View style={styles.row}>
              {(ongoing || ready) && (
                <AppButton
                  label={ongoing ? "Stop pilot" : pilot ? "Review new pilot" : "Review pilot"}
                  variant="outline"
                  onPress={() => setConfirm(true)}
                />
              )}
              {pilot && (
                <AppButton
                  label="Refresh pilot"
                  disabled={busy}
                  variant="outline"
                  onPress={refresh}
                />
              )}
            </View>
          )}
        </>
      ) : null}
    </SettingsSection>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: "row", flexWrap: "wrap", gap: spacing.sm },
  status: { ...typography.bodyStrong, color: colors.textPrimary },
  error: { ...typography.body, color: colors.dangerText }
});
