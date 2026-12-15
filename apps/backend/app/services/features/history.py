"""Separate study history, evaluated at observation start and never stored with sensors."""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, computed_field

from app import questionnaires
from app.repositories.diary_repository import DiaryRepository
from app.schemas.diary import Rating
from app.services.prompt_report import PromptFacts, review_prompt


class HistoryInputs(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    previous_value: Rating | None = None
    age_hours: float | None = Field(default=None, gt=0)

    @computed_field
    @property
    def missing(self) -> bool:
        return self.previous_value is None


@dataclass(frozen=True)
class HistorySource:
    entry_id: UUID
    revision: int
    available_at: datetime
    current_revision: int  # Use for manifest invalidation only.


@dataclass(frozen=True)
class History:
    inputs: HistoryInputs
    provenance: HistorySource | None


def history_at(
    repo: DiaryRepository,
    *,
    cutoff: datetime,
    target: questionnaires.Dimension,
    eligible_ids: Collection[UUID],
    questionnaire_version: str,
) -> History:
    """The caller must supply study-qualified IDs, including phase and enrollment checks."""
    if cutoff.utcoffset() is None:
        raise ValueError("Use an offset-aware cutoff.")
    cutoff = cutoff.astimezone(UTC)
    release = questionnaires.registry.resolve(questionnaire_version)
    if target not in release.required_ratings:
        raise ValueError("Unknown rating dimension.")
    if repo.questionnaire_hashes({release.version}).get(release.version) != release.sha256:
        raise ValueError("Incompatible questionnaire definition.")

    rows = repo.prior_ratings(
        target=target,
        cutoff=cutoff,
        eligible_ids=eligible_ids,
        questionnaire_version=questionnaire_version,
    )
    for row in rows:
        facts = PromptFacts.model_validate({key: row[key] for key in PromptFacts.model_fields})
        if row["value"] is None or not review_prompt(facts, cutoff).timing_eligible:
            continue
        age = cutoff - row["observed_at"].astimezone(UTC)
        return History(
            inputs=HistoryInputs(previous_value=row["value"], age_hours=age.total_seconds() / 3600),
            provenance=HistorySource(
                entry_id=row["entry_id"],
                revision=row["revision"],
                available_at=row["available_at"].astimezone(UTC),
                current_revision=row["current_revision"],
            ),
        )
    return History(inputs=HistoryInputs(), provenance=None)
