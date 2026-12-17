import { readings, type WearableStatus } from "../../api/wearables";
import { syncRow } from "../../utils/wearableStatus";
import InfoText from "../ui/InfoText";
import FeatureSectionCard from "./FeatureSectionCard";
import FeatureValueRow from "./FeatureValueRow";

const labels = { steps: "Steps", heart_rate: "Heart rate", sleep: "Sleep" };

export default function WatchSyncDetails({ connection }: { connection: WearableStatus }) {
  if (!connection.google_health || !connection.sync || !connection.granted.length) return null;
  const { sync, granted } = connection;
  const current = granted.filter((name) => sync[name].status === "ok").length;
  const summary = granted.every((name) => sync[name].status === "pending")
    ? "Waiting for first sync"
    : `${current} of ${granted.length} up to date`;

  return (
    <FeatureSectionCard title="Sync details" summary={summary}>
      {readings.map((name) => (
        <FeatureValueRow key={name} label={labels[name]} {...syncRow(sync[name])} />
      ))}
      <InfoText tone="helper">
        Times are local. A sync can succeed even if your watch has no new readings.
      </InfoText>
    </FeatureSectionCard>
  );
}
