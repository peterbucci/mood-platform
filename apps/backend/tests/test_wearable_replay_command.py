"""Exercise the documented replay command using only synthetic inputs."""

import json
import os
import runpy
import socket
import subprocess
import sys
from pathlib import Path
from typing import Never

import httpx
import pytest
from app import settings
from app.services import fitbit_data_client

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "replay_wearables.py"


def test_replay_is_byte_identical_across_time_zones_and_legacy_configuration() -> None:
    # Windows needs SYSTEMROOT and APPDATA to locate system libraries and user-site packages.
    env = {key: os.environ[key] for key in ("SYSTEMROOT", "APPDATA") if key in os.environ}
    command = [sys.executable, str(SCRIPT.relative_to(ROOT))]
    env.update(TZ="UTC", PYTHONHASHSEED="11")
    output = subprocess.check_output(command, cwd=ROOT, env=env, timeout=30)
    env.update(TZ="Asia/Taipei", PYTHONHASHSEED="29", FITBIT_STATIC_PAYLOAD='{"steps":99999}')
    assert subprocess.check_output(command, cwd=ROOT, env=env, timeout=30) == output

    first, second = json.loads(output)
    assert first["observed_at"] == "2026-01-15T15:00:00Z"
    assert second["observed_at"] == "2026-01-15T19:00:00Z"
    early = {row["record_id"]: row for row in first["readings"]}
    later = {row["record_id"]: row for row in second["readings"]}
    assert early["night"]["signal"] == "sleep"
    assert early["gap"]["value"] is None and early["gap"]["missing_reason"]
    assert early["morning"]["revision"] == 1
    assert later["morning"]["revision"] == 2
    assert {"late", "spike"}.isdisjoint(early)
    assert {"late", "spike"} <= later.keys()

    normal, afternoon = json.loads(
        subprocess.check_output([*command, "--on-time"], cwd=ROOT, env=env, timeout=30)
    )
    assert normal["observed_at"] == first["observed_at"]
    assert [row for row in normal["readings"] if row["record_id"] != "late"] == first["readings"]
    assert normal["readings"][-1]["record_id"] == "late"
    assert normal["readings"][-1]["available_at"] == "2026-01-15T14:56:00Z"
    assert [row["record_id"] for row in afternoon["readings"]] == list(later)


def test_replay_never_calls_live_providers_or_loads_settings(monkeypatch, capsys) -> None:
    def forbidden(*args, **kwargs) -> Never:
        pytest.fail("Replay attempted network access or used a configured provider")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", forbidden)
    monkeypatch.setattr(fitbit_data_client.FitbitSignalPullClient, "__init__", forbidden)
    monkeypatch.setattr(fitbit_data_client, "build_fitbit_client", forbidden)
    monkeypatch.setattr(fitbit_data_client, "get_settings", forbidden)
    monkeypatch.setattr(settings, "get_settings", forbidden)
    monkeypatch.setattr(sys, "argv", [str(SCRIPT)])
    monkeypatch.setattr(sys, "path", sys.path.copy())
    try:
        runpy.run_path(str(SCRIPT), run_name="__main__")
    except SystemExit as exc:
        assert exc.code in (None, 0)
    assert len(json.loads(capsys.readouterr().out)) == 2
