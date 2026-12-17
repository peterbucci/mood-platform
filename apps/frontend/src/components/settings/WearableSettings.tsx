import { getWearableStatus } from "../../api/wearables";
import { useDiaryResource } from "../../hooks/useDiaryResource";
import { useGoogleHealth } from "../../hooks/useGoogleHealth";
import { wearableCopy } from "../../utils/wearableStatus";
import WatchSyncDetails from "../features/WatchSyncDetails";
import AppButton from "../ui/AppButton";
import InfoText from "../ui/InfoText";
import SettingsSection from "./SettingsSection";

export default function WearableSettings({ initiallyOpen }: { initiallyOpen?: boolean }) {
  const { data, failed, needsAccess, retry } = useDiaryResource(getWearableStatus);
  const { phase, notice, refresh, connect, confirm, cancel, disconnect } = useGoogleHealth(retry);
  const copy = data && wearableCopy(data);
  const unavailable = needsAccess
    ? "Verify your owner key in Diary access."
    : "Could not check wearable sync.";
  const loading = !data && !failed;
  const canDisconnect =
    data?.google_health &&
    (data.status === "connected" ||
      data.status === "partial" ||
      data.status === "reconnect_required");
  const busy = phase === "start" || phase === "unlink";
  const confirming = phase === "confirm" || phase === "unlink";

  return (
    <SettingsSection
      name="watch"
      tone="blue"
      title="Watch connection"
      initiallyOpen={initiallyOpen}
      summary={copy?.title ?? (failed ? unavailable : "Checking wearable connection...")}
      disabled={loading || busy}
      warning={failed || copy?.warning}
      onCollapse={phase === "confirm" ? cancel : undefined}
    >
      {notice && <InfoText tone={notice.tone}>{notice.message}</InfoText>}
      {confirming ? (
        <>
          <InfoText>
            Disconnect Google Health? This stops access to new readings. Your diary and past
            readings will stay here.
          </InfoText>
          <AppButton label="Disconnect" variant="danger" onPress={disconnect} isLoading={busy} />
          <AppButton label="Keep connection" variant="outline" onPress={cancel} disabled={busy} />
        </>
      ) : phase === "browser" ? (
        <InfoText>
          Finish in your browser, then return here. If your connection hasn’t updated, refresh the
          status.
        </InfoText>
      ) : (
        <>
          {copy && <InfoText>{copy.message}</InfoText>}
          {data && <WatchSyncDetails connection={data} />}
          {failed && <InfoText>Your diary works without a wearable.</InfoText>}
          {copy?.action && (
            <>
              {data?.status === "partial" || data?.status === "connected" ? (
                <InfoText tone="helper">
                  Choose which readings to share on Google's permission screen.
                </InfoText>
              ) : (
                <InfoText tone="helper">
                  To compare readings with your check-ins, this diary asks for read-only access to
                  activity and fitness (steps), health metrics (heart rate) and sleep. Choose which
                  categories to allow on Google's screen. You can disconnect here at any time.
                  {data?.google_health &&
                    (data.sync
                      ? " Allowed readings will sync automatically."
                      : " Automatic sync is off on this server.")}
                </InfoText>
              )}
              <AppButton label={copy.action} onPress={connect} isLoading={busy} />
            </>
          )}
          {canDisconnect && (
            <AppButton
              label="Disconnect Google Health"
              variant="outline"
              onPress={confirm}
              disabled={busy}
            />
          )}
        </>
      )}
      {!confirming && (
        <AppButton
          label={failed ? "Try again" : "Refresh status"}
          onPress={refresh}
          disabled={loading || busy}
          variant="outline"
        />
      )}
    </SettingsSection>
  );
}
