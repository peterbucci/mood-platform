import type { ReactNode } from "react";
import { View } from "react-native";

import { formatReading, groupReadings, readingContext } from "../../utils/featureFormatting";
import { formatFeatureSource } from "../../utils/featureHistoryFormatting";
import type { SignalReading } from "../../utils/wearableSignals";
import InfoText from "../ui/InfoText";
import FeatureSectionCard from "./FeatureSectionCard";
import FeatureValueRow from "./FeatureValueRow";

const explanations: Record<NonNullable<SignalReading["missingReason"]>, string> = {
  absent: "No reading was saved.",
  denied: "Permission to read this was turned off.",
  unsupported: "This reading isn’t supported.",
  gap: "The watch didn’t record this period.",
  malformed: "The saved reading couldn’t be used.",
  stale: "This reading was already out of date at check-in.",
  unsupported_interval: "The watch recorded a different time period.",
  conflicting_samples: "The saved readings disagreed.",
  insufficient_coverage: "Too little of this period was recorded."
};

function coverageText({ coverage, value }: SignalReading) {
  if (value === null) return "No reading";
  if (coverage?.fraction == null) return null;
  const percent = Math.round(coverage.fraction * 100);
  return coverage.observedMinutes == null
    ? `${percent}%`
    : `${coverage.observedMinutes} min (${percent}%)`;
}

type Props = { readings: SignalReading[]; details: ReactNode };

export default function ReadingGroups({ readings, details }: Props) {
  const groups = groupReadings(readings);
  return (
    <>
      {!groups.length && <InfoText tone="muted">No supported readings to show.</InfoText>}
      {groups.map(({ title, rows, summary }) => (
        <FeatureSectionCard key={title} title={title} summary={summary}>
          {rows.map((reading) => {
            const context = readingContext(reading);
            return (
              <View key={reading.definition.key}>
                <FeatureValueRow
                  label={reading.definition.label}
                  value={reading.value === null ? "No reading" : formatReading(reading)}
                />
                {context && <InfoText tone="helper">{context}</InfoText>}
                {reading.missingReason && (
                  <InfoText tone="helper">{explanations[reading.missingReason]}</InfoText>
                )}
              </View>
            );
          })}
        </FeatureSectionCard>
      ))}
      <FeatureSectionCard title="Source and coverage">
        {details}
        {groups.flatMap(({ rows }) =>
          rows.map((reading) => {
            if (!reading.coverage && !reading.source) return null;
            const source = reading.source?.name ? formatFeatureSource(reading.source.name) : null;
            const value = [source, coverageText(reading)].filter(Boolean).join(" · ");
            return value ? (
              <FeatureValueRow
                key={reading.definition.key}
                label={reading.definition.label}
                value={value}
              />
            ) : null;
          })
        )}
      </FeatureSectionCard>
    </>
  );
}
