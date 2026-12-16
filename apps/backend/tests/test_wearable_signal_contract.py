"""The mobile mapping tests consume the same synthetic examples as these backend checks."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.schemas.responses import FeatureResponse
from app.schemas.wearable import UNITS, MissingReason, Signal, WearableReading
from app.services.features.snapshot import build_snapshot
from app.services.fitbit_data_client import StaticFitbitPayloadClient
from app.services.fitbit_feature_builder import build_feature_payload

FIXTURE = Path(__file__).resolve().parents[2] / "frontend/src/utils/fixtures/wearableSignals.json"
CUTOFF = datetime(2026, 1, 15, 10, tzinfo=UTC)


def reading(
    signal: Signal, minutes_ago: int, value: float | None, reason: MissingReason | None = None
) -> WearableReading:
    sleep = signal == "sleep" and value is not None
    return WearableReading(
        subject_id="synthetic",
        source="test-watch",
        record_id=f"{signal}-{minutes_ago}",
        revision=1,
        signal=signal,
        unit=UNITS[signal],
        time_zone="UTC",
        start_at=CUTOFF - timedelta(minutes=minutes_ago),
        end_at=CUTOFF - timedelta(hours=2) if sleep else None,
        is_main_sleep=True if sleep else None,
        available_at=CUTOFF,
        value=value,
        missing_reason=reason,
    )


def test_mobile_examples_match_stored_signal_summaries() -> None:
    examples = json.loads(FIXTURE.read_text(encoding="utf-8"))
    current = [reading("steps", i, 0) for i in range(1, 25)]
    current.extend(reading("heart_rate", i, 72.5) for i in range(1, 25))
    current.append(reading("sleep", 600, 427.75))
    missing = [reading("heart_rate", 1, None, "denied"), reading("sleep", 1, None, "unsupported")]
    for name, rows in [("current", current), ("missing", missing)]:
        snapshot = build_snapshot(
            StaticFitbitPayloadClient(readings=rows), subject_id="synthetic", observed_at=CUTOFF
        )
        assert snapshot == examples[name]


def test_mobile_legacy_example_matches_feature_response() -> None:
    legacy = json.loads(FIXTURE.read_text(encoding="utf-8"))["legacy"]
    feature = FeatureResponse.model_validate(legacy)
    assert feature.model_dump(mode="json", exclude_none=True) == legacy
    # Historical API data may also include fields absent from the current builder.
    payload = build_feature_payload(raw_fitbit_data=feature.data, anchor_datetime=CUTOFF)
    for key in ("steps", "heart_rate", "sleep"):
        assert payload[key] == feature.data[key]
