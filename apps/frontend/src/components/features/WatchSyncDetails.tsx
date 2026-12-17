import { readings, type WearableStatus } from "../../api/wearables";
import { setupGuidance, syncGuidance, syncRow } from "../../utils/wearableStatus";
import InfoText from "../ui/InfoText";
import FeatureSectionCard from "./FeatureSectionCard";
import FeatureValueRow from "./FeatureValueRow";

const labels = { steps: "Steps", heart_rate: "Heart rate", sleep: "Sleep" };

export default function WatchSyncDetails({ connection }: { connection: WearableStatus }) {
  if (connection.status === "invalid_settings") {
    const issues = connection.setup_issues;
    return (
      <FeatureSectionCard title="Setup details" summary="Check server settings">
        {issues?.length ? (
          issues.map((issue) => <InfoText key={issue}>{setupGuidance[issue]}</InfoText>)
        ) : (
          <InfoText>Check the Google Health settings on the diary server.</InfoText>
        )}
        <InfoText tone="helper">
          After correcting the settings, restart the diary server and worker, then refresh the
          status.
        </InfoText>
      </FeatureSectionCard>
    );
  }
  if (!connection.google_health || !connection.sync || !connection.granted.length) return null;
  const { sync, granted } = connection;
  const rows = granted.map((name) => sync[name]);
  const current = rows.filter((row) => row.status === "ok").length;
  const summary = rows.every((row) => row.status === "pending")
    ? "Waiting for first sync"
    : `${current} of ${granted.length} up to date`;

  return (
    <FeatureSectionCard title="Sync details" summary={summary}>
      {readings.map((name) => (
        <FeatureValueRow
          key={name}
          label={labels[name]}
          {...syncRow(sync[name], granted.includes(name))}
        />
      ))}
      {syncGuidance(rows).map((tip) => (
        <InfoText key={tip}>{tip}</InfoText>
      ))}
      <InfoText tone="helper">
        Times are local. Refresh status checks what the diary has already received.
      </InfoText>
    </FeatureSectionCard>
  );
}
