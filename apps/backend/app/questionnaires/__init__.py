"""Immutable instrument releases shared by the API, Expo bundle and rating exports."""

import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StringConstraints, model_validator

Dimension = Literal["pleasantness", "activation", "energy", "stress"]
DIMENSIONS = ("pleasantness", "activation", "energy", "stress")
Version = Annotated[str, StringConstraints(pattern=r"^v[1-9][0-9]*$")]
Text = Annotated[str, StringConstraints(pattern=r"\S")]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Question(_Frozen):
    key: Dimension
    title: Text
    question: Text
    hint: Text
    anchors: tuple[Text, ...] = Field(min_length=7, max_length=7)


class Context(_Frozen):
    key: Literal["activity", "social", "location"]
    title: Text
    options: tuple[Text, ...] = Field(min_length=1)


class Questionnaire(_Frozen):
    version: Version
    effective_date: date
    reason: Text
    questions: tuple[Question, ...]
    contexts: tuple[Context, ...]
    emotions: tuple[Text, ...] = Field(min_length=1)
    note_max_length: StrictInt = Field(ge=1, le=2000)
    required_ratings: tuple[Dimension, ...]
    personal_min_ratings: StrictInt = Field(ge=0, le=4)

    @model_validator(mode="after")
    def check_contract(self) -> Self:
        # Schema 1 has four 1–7 ratings. A change outside that contract needs a migration.
        if sorted(q.key for q in self.questions) != sorted(DIMENSIONS):
            raise ValueError("Each rating must appear exactly once.")
        if sorted(self.required_ratings) != sorted(DIMENSIONS):
            raise ValueError("Research completion requires all four ratings.")
        if sorted(c.key for c in self.contexts) != ["activity", "location", "social"]:
            raise ValueError("Each optional context must appear exactly once.")
        for choices in (self.emotions, *(c.options for c in self.contexts)):
            if len(choices) != len(set(choices)):
                raise ValueError("Duplicate optional choice.")
        return self

    @property
    def sha256(self) -> str:
        canonical = json.dumps(
            self.model_dump(mode="json"), ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class PoolingRule(_Frozen):
    versions: tuple[Version, ...] = Field(min_length=2)
    reason: Text


class Registry(_Frozen):
    current: Version
    versions: tuple[Questionnaire, ...]
    pooling_rules: tuple[PoolingRule, ...]

    @model_validator(mode="after")
    def check_releases(self) -> Self:
        known = {item.version for item in self.versions}
        if self.current not in known or len(known) != len(self.versions):
            raise ValueError("The current release must exist and all version IDs must be unique.")
        seen: set[frozenset[str]] = set()
        for rule in self.pooling_rules:
            group = frozenset(rule.versions)
            if len(group) != len(rule.versions) or not group <= known or group in seen:
                raise ValueError("Pooling requires a unique set of distinct, released versions.")
            seen.add(group)
        return self

    def resolve(self, version: str) -> Questionnaire:
        for item in self.versions:
            if item.version == version:
                return item
        raise ValueError("Unknown questionnaire version.")

    def pooling_rule(self, versions: set[str]) -> PoolingRule | None:
        # Only an exact reviewed group is allowed. Compatibility is not transitive.
        return next((r for r in self.pooling_rules if set(r.versions) == versions), None)


registry = Registry.model_validate_json(Path(__file__).with_name("registry.json").read_bytes())
