"""Authenticated test requests exercise the same owner middleware as the device."""

import secrets
from collections.abc import Iterator
from contextlib import contextmanager

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


@contextmanager
def owner_client(app: FastAPI) -> Iterator[TestClient]:
    key = secrets.token_urlsafe(32)
    with pytest.MonkeyPatch.context() as env:
        env.setenv("OWNER_API_KEY", key)
        with TestClient(app, headers={"Authorization": f"Bearer {key}"}) as client:
            yield client
