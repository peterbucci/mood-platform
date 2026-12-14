"""Naming convention for dedicated synthetic databases, independent of authentication."""

import re


def is_demo_database(name: str | None) -> bool:
    return re.fullmatch(r"mood_demo(?:_[a-z0-9]+)*", name or "") is not None
