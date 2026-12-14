"""Release validation independent of the database or the current mobile bundle."""

from pathlib import Path

import pytest
from app import questionnaires
from pydantic import ValidationError


def test_v1_matches_published_wording_and_is_deeply_immutable():
    v1 = questionnaires.registry.resolve("v1")
    path = Path(__file__).resolve().parents[3] / "research/questionnaires/v1.md"
    document = " ".join(path.read_text(encoding="utf-8").split())
    assert v1.effective_date.isoformat() == "2026-12-14"
    for question in v1.questions:
        assert question.question in document and question.hint in document
        for index, label in enumerate(question.anchors, start=1):
            assert f"{index}. {label}" in document
    with pytest.raises(ValidationError):
        v1.questions[0].question = "Edited"
    with pytest.raises(TypeError):
        v1.contexts[0].options[0] = "Edited"


@pytest.mark.parametrize(
    "override",
    [
        {"reason": " "},
        {"effective_date": "yesterday"},
        {"questions": []},
        {"required_ratings": ["energy"] * 4},
        {"contexts": []},
        {"emotions": ["Calm", "Calm"]},
        {"personal_min_ratings": 5},
        {"note_max_length": 0},
    ],
)
def test_incomplete_release_cannot_be_registered(override):
    v1 = questionnaires.registry.resolve("v1").model_dump(mode="json")
    with pytest.raises(ValidationError):
        questionnaires.Questionnaire.model_validate(v1 | override)


def test_registry_rejects_ambiguous_releases_and_implicit_compatibility():
    base = questionnaires.registry.resolve("v1").model_dump(mode="json")
    config = {
        "current": "v3",
        "versions": [base | {"version": name} for name in ("v1", "v2", "v3")],
        "pooling_rules": [
            {"versions": ["v1", "v2"], "reason": "Synthetic pair A"},
            {"versions": ["v2", "v3"], "reason": "Synthetic pair B"},
        ],
    }
    registry = questionnaires.Registry.model_validate(config)
    assert registry.pooling_rule({"v1", "v2"}).reason == "Synthetic pair A"
    assert registry.pooling_rule({"v1", "v3"}) is None
    assert registry.pooling_rule({"v1", "v2", "v3"}) is None
    for bad in [
        {"current": "v4"},
        {"versions": [*config["versions"], base]},
        {"pooling_rules": [{"versions": ["v1", "v1"], "reason": "Duplicate"}]},
        {"pooling_rules": [{"versions": ["v1", "v4"], "reason": "Unknown"}]},
        {"pooling_rules": [{"versions": ["v1", "v2"], "reason": ""}]},
        {
            "pooling_rules": [
                *config["pooling_rules"],
                {"versions": ["v2", "v1"], "reason": "Duplicate"},
            ]
        },
    ]:
        with pytest.raises(ValidationError):
            questionnaires.Registry.model_validate(config | bad)
    base["questions"][0]["anchors"].pop()
    with pytest.raises(ValidationError):
        questionnaires.Registry.model_validate(config)
