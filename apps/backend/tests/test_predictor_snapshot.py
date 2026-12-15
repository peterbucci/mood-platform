"""Only supported, typed sensor values may enter the wearable vector."""

from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, Mock
from uuid import uuid4

import pytest
from app import worker
from app.repositories.diary_repository import DiaryRepository
from app.schemas.predictors import VERSION, PredictorSnapshot, SensorPredictors
from app.schemas.wearable import WearableReading
from app.services.features.snapshot import SLEEP_VERSION, build_snapshot, predictors_for_entry
from app.services.fitbit_data_client import StaticFitbitPayloadClient
from pydantic import ValidationError

NOW = datetime(2026, 1, 15, 10, tzinfo=UTC)


def snapshot(*, version=VERSION, missing=False):
    rows = []
    for i in range(1, 25):
        for signal, unit, value in [("steps", "steps", 0), ("heart_rate", "bpm", 72)]:
            rows.append(
                WearableReading(
                    subject_id="synthetic",
                    source="test-watch",
                    record_id=str(i),
                    revision=1,
                    time_zone="UTC",
                    signal=signal,
                    unit=unit,
                    start_at=NOW - timedelta(minutes=i),
                    available_at=NOW,
                    value=None if missing else value,
                    missing_reason="denied" if missing else None,
                )
            )
    return build_snapshot(
        StaticFitbitPayloadClient(readings=rows),
        subject_id="synthetic",
        observed_at=NOW,
        version=version,
    )


def test_only_supported_numeric_values_survive_json_round_trip():
    data = snapshot()
    checked = PredictorSnapshot.model_validate(data)
    restored = PredictorSnapshot.model_validate_json(checked.model_dump_json())
    assert restored.predictors.model_dump_json(exclude_none=True) == (
        '{"steps_per_observed_minute":0.0,"mean_heart_rate_bpm":72.0}'
    )
    assert data["analysis_eligible"] is None
    assert data["signals"]["steps"]["coverage"] == 0.8
    assert data["signals"]["sleep"]["missing_reason"] == "absent"


def test_all_missing_preserves_provenance_and_cannot_become_a_training_example():
    data = snapshot(missing=True)
    assert data["predictors"] == {}
    assert data["analysis_eligible"] is False
    assert data["missing_reason"] == "no_measurements"
    for key in ("steps", "heart_rate"):
        signal = data["signals"][key]
        assert signal["source"] == "test-watch"
        assert signal["coverage"] == 0
        assert signal["available_at"] == data["cutoff"]
        assert signal["missing_reason"] == "denied"
    with pytest.raises(ValidationError):
        PredictorSnapshot.model_validate({**data, "analysis_eligible": True})


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("moodCategory", "neutral"),
        ("signals.labels", {"moodEmotion": "Calm"}),
        ("signals.steps.note", "synthetic text"),
        ("signals.sleep.bedtime.extra", {"nested": [{"energy": 7}]}),
        ("predictors.activation", 3),
        ("predictors.unrecognized", 0),
        ("predictors.mean_heart_rate_bpm", "72"),
        ("predictors.mean_heart_rate_bpm", {"stress": 5}),
        ("predictors.steps_per_observed_minute", False),
        ("predictors.steps_per_observed_minute", float("nan")),
        ("predictors.steps_per_observed_minute", 7),
        ("predictors.sleep_minutes", 420),
        ("signals.steps.available_at", "2026-01-15T10:00:01Z"),
        ("signals.steps.coverage", 1),
        ("signals.steps.observed_minutes", 1),
        ("signals.steps.unit", "bpm"),
        ("window_end", "2026-01-15T10:01:00Z"),
        ("analysis_eligible", True),
        ("extractor_version", SLEEP_VERSION),
    ],
)
def test_read_rejects_untrusted_fields_and_inconsistent_metadata(path, value):
    data = snapshot()
    target = data
    *parents, key = path.split(".")
    for parent in parents:
        target = target[parent]
    target[key] = value
    repo = Mock(spec=DiaryRepository)
    repo.completed_snapshot.return_value = (NOW, False, data)
    with pytest.raises(ValueError):
        predictors_for_entry(repo, uuid4())


def test_reader_binds_version_cutoff_and_retrospective_status_to_the_diary_entry():
    repo = Mock(spec=DiaryRepository)
    for row in [
        None,
        (NOW, False, snapshot(version=SLEEP_VERSION)),
        (NOW, False, {"clientFeatures": {"moodEmotion": "Happy"}}),
        (NOW + timedelta(seconds=1), False, snapshot()),
        (NOW, True, snapshot()),
    ]:
        repo.completed_snapshot.return_value = row
        with pytest.raises(ValueError):
            predictors_for_entry(repo, uuid4())
    repo.completed_snapshot.return_value = (NOW, False, snapshot())
    entry_id = uuid4()
    assert predictors_for_entry(repo, entry_id) == SensorPredictors(
        steps_per_observed_minute=0, mean_heart_rate_bpm=72
    )
    repo.completed_snapshot.assert_called_with(entry_id, VERSION)


def test_worker_keeps_invalid_jobs_pending_without_logging_payload(monkeypatch, caplog):
    monkeypatch.setenv("FEATURE_EXTRACTOR_VERSION", VERSION)
    repo = Mock()
    valid = uuid4()
    repo.pending.return_value = [(uuid4(), NOW, False), (uuid4(), NOW, False), (valid, NOW, False)]
    monkeypatch.setattr(worker, "DiaryRepository", Mock(return_value=repo))
    invalid = snapshot()
    invalid["signals"]["heart_rate"]["private"] = {"note": "synthetic-canary"}
    extract = Mock(side_effect=[invalid, snapshot(version=SLEEP_VERSION), snapshot(missing=True)])
    assert worker.process_pending_once(session_factory=MagicMock(), diary_extractor=extract) == 1
    repo.fulfill.assert_called_once_with(valid, VERSION, snapshot(missing=True))
    assert "synthetic-canary" not in caplog.text
