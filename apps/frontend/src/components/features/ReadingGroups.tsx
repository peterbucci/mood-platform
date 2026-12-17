import type { ReactNode } from "react";

import { groupReadings, readingContext, readingCoverage } from "../../utils/featureFormatting";
import { formatFeatureSource } from "../../utils/featureHistoryFormatting";
import { readingRow } from "../../utils/readingValue";
import type { SignalReading } from "../../utils/wearableSignals";
import InfoText from "../ui/InfoText";
import FeatureSectionCard from "./FeatureSectionCard";
import FeatureValueRow from "./FeatureValueRow";

type Props = { readings: SignalReading[]; details: ReactNode; windowMinutes?: number };

export default function ReadingGroups({ readings, details, windowMinutes }: Props) {
  const groups = groupReadings(readings, windowMinutes);
  return (
    <>
      {!groups.length && <InfoText tone="muted">No supported readings to show.</InfoText>}
      {groups.map(({ title, rows, ...summary }) => (
        <FeatureSectionCard key={title} title={title} {...summary}>
          {rows.map((reading) => (
            <FeatureValueRow
              key={reading.definition.key}
              {...readingRow(reading)}
              description={readingContext(reading, windowMinutes)}
            />
          ))}
        </FeatureSectionCard>
      ))}
      <FeatureSectionCard title="Source and coverage">
        {details}
        {groups.flatMap(({ rows }) =>
          rows.map((reading) => {
            if (!reading.coverage && !reading.source) return null;
            const source = reading.source?.name ? formatFeatureSource(reading.source.name) : null;
            const value = [source, readingCoverage(reading, windowMinutes)]
              .filter(Boolean)
              .join(" · ");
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
