"""Private offline join of a prespecified observation set to its personal features."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.repositories.diary_repository import DiaryRepository
from app.repositories.wearable_repository import WearableRepository
from app.schemas.predictors import PredictorSnapshot
from app.schemas.wearable import GOOGLE_WEARABLES_SOURCE
from app.services.features.baselines import PersonalFeatures, personal_features


@dataclass(frozen=True)
class BaselineRow:
    entry_id: UUID
    revision: int
    features: PersonalFeatures


def baseline_export(
    repo: DiaryRepository,
    entry_ids: Sequence[UUID],
    *,
    study_start: datetime,
    study_zone: str,
    google_only: bool,
) -> tuple[BaselineRow, ...]:
    """Keep caller order and missing sensor rows. The study supplies its eligible event IDs."""
    if not isinstance(google_only, bool):
        raise ValueError("Select live or synthetic readings explicitly.")
    requested = set(entry_ids)
    if not requested or len(requested) != len(entry_ids):
        raise ValueError("Select distinct study entries.")
    rows = repo.real_time_snapshots(entry_ids)
    indexed = {row["entry_id"]: row for row in rows}
    if len(rows) != len(entry_ids) or indexed.keys() != requested:
        raise ValueError("Every selected entry needs one eligible real-time snapshot.")

    reader = WearableRepository(repo.session, repo.owner, google_only=google_only)
    result = []
    for entry_id in entry_ids:
        row = indexed[entry_id]
        if row["retrospective"]:
            raise ValueError("Recalled observations cannot enter prospective comparisons.")
        snapshot = PredictorSnapshot.model_validate(row["data"])
        snapshot.check_observation(row["cutoff"], retrospective=False)
        signals = snapshot.signals
        for signal in (signals.steps, signals.heart_rate, signals.sleep):
            live = signal.source == GOOGLE_WEARABLES_SOURCE
            if signal.source is not None and live != google_only:
                raise ValueError("Snapshot and study sources disagree.")
        features = personal_features(
            reader,
            subject_id=str(repo.owner),
            snapshot=snapshot,
            study_start=study_start,
            study_zone=study_zone,
            observation_zone=row["time_zone"],
        )
        result.append(BaselineRow(entry_id, row["revision"], features))
    return tuple(result)
