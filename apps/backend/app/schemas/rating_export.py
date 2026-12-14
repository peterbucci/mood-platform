"""Private rating extracts, separate from study eligibility and predictor exports."""

from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from app.questionnaires import PoolingRule, Questionnaire
from app.schemas.diary import Rating


class RatingSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entry_ids: list[UUID] = Field(min_length=1, max_length=100)

    @field_validator("entry_ids")
    @classmethod
    def unique_entries(cls, ids: list[UUID]) -> list[UUID]:
        if len(set(ids)) != len(ids):
            raise ValueError("Select each entry only once.")
        return ids


class ExportedQuestionnaire(BaseModel):
    definition: Questionnaire
    sha256: str


class RatingRow(BaseModel):
    entry_id: UUID
    revision: int
    questionnaire_version: str
    observed_at: AwareDatetime
    pleasantness: Rating | None
    activation: Rating | None
    energy: Rating | None
    stress: Rating | None


class RatingExport(BaseModel):
    questionnaires: list[ExportedQuestionnaire]
    pooling_rule: PoolingRule | None
    rows: list[RatingRow]
