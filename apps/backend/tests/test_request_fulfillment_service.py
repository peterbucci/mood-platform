from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any

import psycopg
from app.db.session import to_sqlalchemy_database_url
from app.repositories.feature_request_repository import FeatureRequestRepository
from app.services.request_fulfillment_service import RequestFulfillmentService
from psycopg import sql
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker


def _find_backend_root() -> Path:
    file_path = Path(__file__).resolve()
    for parent in file_path.parents:
        if (parent / "alembic.ini").exists() and (parent / "app").is_dir():
            return parent
        nested_backend = parent / "apps" / "backend"
        if (nested_backend / "alembic.ini").exists() and (nested_backend / "app").is_dir():
            return nested_backend
    raise RuntimeError("Could not locate backend root containing alembic.ini and app/.")


ROOT_DIR = _find_backend_root()
ALEMBIC_CONFIG = ROOT_DIR / "alembic.ini"


class FakeFitbitServerError(Exception):
    def __init__(self, status_code: int) -> None:
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code


class FakeFitbitClient:
    def __init__(self, scripted_responses: dict[str, list[Any]]) -> None:
        self._scripted_responses = {
            user_id: list(items) for user_id, items in scripted_responses.items()
        }
        self.calls_by_user: dict[str, int] = {}

    def fetch_user_data(self, *, user_id: str) -> dict[str, Any]:
        self.calls_by_user[user_id] = self.calls_by_user.get(user_id, 0) + 1
        queue = self._scripted_responses.get(user_id, [])
        if not queue:
            return {}

        next_item = queue.pop(0)
        if isinstance(next_item, Exception):
            raise next_item
        if callable(next_item):
            return next_item()
        return next_item


def test_fulfillment_fail_fast_schedules_retry_for_transient_error(caplog) -> None:
    user_id = "00000000-0000-0000-0000-00000000ee01"
    request_id = "req_retry_partial"

    with _temporary_database() as database_url:
        _run_alembic_upgrade(database_url=database_url)
        _insert_request(
            database_url=database_url,
            request_id=request_id,
            user_id=user_id,
            created_at=1700000000,
            status="pending",
            source="phone",
            feature_id=None,
        )

        fitbit_client = FakeFitbitClient(
            {
                user_id: [
                    ConnectionError("temporary network issue"),
                    FakeFitbitServerError(status_code=503),
                    {"steps": {"count": 4321}},
                ]
            }
        )

        with _sqlalchemy_session(database_url) as session:
            service = RequestFulfillmentService(
                repository=FeatureRequestRepository(session=session),
                fitbit_client=fitbit_client,
                backoff_seconds=(0.001, 0.001, 0.001),
                sleep_func=lambda _: None,
            )
            caplog.set_level(logging.INFO)
            stats = service.process_pending_requests()

        assert stats.processed == 1
        assert stats.fulfilled == 0
        assert stats.failed == 1
        assert fitbit_client.calls_by_user[user_id] == 1
        assert "Scheduled retry for request" in caplog.text

        with psycopg.connect(database_url) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT status, "featureId", attempts, "nextAttemptAt", "lastErrorSignal"
                    FROM requests
                    WHERE id = %s
                    """,
                    (request_id,),
                )
                request_row = cursor.fetchone()

                cursor.execute(
                    """
                    SELECT data
                    FROM features
                    WHERE "userId" = %s
                    """,
                    (user_id,),
                )
                feature_rows = cursor.fetchall()

        assert request_row is not None
        assert request_row[0] == "pending"
        assert request_row[1] is None
        assert request_row[2] == 1
        assert isinstance(request_row[3], int)
        assert request_row[4] in ("ConnectionError", "FakeFitbitServerError")
        assert len(feature_rows) == 0


def test_worker_continues_after_single_request_failure(caplog) -> None:
    failing_user_id = "00000000-0000-0000-0000-00000000ee02"
    success_user_id = "00000000-0000-0000-0000-00000000ee03"
    failing_request_id = "req_fail"
    success_request_id = "req_success"

    with _temporary_database() as database_url:
        _run_alembic_upgrade(database_url=database_url)
        _insert_request(
            database_url=database_url,
            request_id=failing_request_id,
            user_id=failing_user_id,
            created_at=1700000000,
            status="pending",
            source="phone",
            feature_id=None,
        )
        _insert_request(
            database_url=database_url,
            request_id=success_request_id,
            user_id=success_user_id,
            created_at=1700000001,
            status="pending",
            source="phone",
            feature_id=None,
        )

        fitbit_client = FakeFitbitClient(
            {
                failing_user_id: [
                    ConnectionError("network"),
                    ConnectionError("network"),
                    ConnectionError("network"),
                    ConnectionError("network"),
                ],
                success_user_id: [{"steps": {"count": 999}}],
            }
        )

        with _sqlalchemy_session(database_url) as session:
            service = RequestFulfillmentService(
                repository=FeatureRequestRepository(session=session),
                fitbit_client=fitbit_client,
                backoff_seconds=(0.001, 0.001, 0.001),
                sleep_func=lambda _: None,
            )
            caplog.set_level(logging.INFO)
            stats = service.process_pending_requests()

        assert stats.processed == 2
        assert stats.fulfilled == 1
        assert stats.failed == 1
        assert "Failed to process request req_fail." in caplog.text

        with psycopg.connect(database_url) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT status, "featureId"
                    FROM requests
                    WHERE id = %s
                    """,
                    (failing_request_id,),
                )
                failing_row = cursor.fetchone()
                cursor.execute(
                    """
                    SELECT status, "featureId"
                    FROM requests
                    WHERE id = %s
                    """,
                    (success_request_id,),
                )
                success_row = cursor.fetchone()
                cursor.execute(
                    """
                    SELECT COUNT(*)
                    FROM features
                    WHERE "userId" = %s
                    """,
                    (success_user_id,),
                )
                success_feature_count = cursor.fetchone()[0]

        assert failing_row == ("pending", None)
        assert success_row is not None
        assert success_row[0] == "fulfilled"
        assert success_row[1] is not None
        assert success_feature_count == 1


def test_canceled_requests_are_not_selected_for_fulfillment() -> None:
    pending_user_id = "00000000-0000-0000-0000-00000000ee08"
    canceled_user_id = "00000000-0000-0000-0000-00000000ee09"
    pending_request_id = "req_pending_selected"
    canceled_request_id = "req_canceled_not_selected"

    with _temporary_database() as database_url:
        _run_alembic_upgrade(database_url=database_url)
        _insert_request(
            database_url=database_url,
            request_id=pending_request_id,
            user_id=pending_user_id,
            created_at=1700000200,
            status="pending",
            source="phone",
            feature_id=None,
        )
        _insert_request(
            database_url=database_url,
            request_id=canceled_request_id,
            user_id=canceled_user_id,
            created_at=1700000201,
            status="canceled",
            source="phone",
            feature_id=None,
        )

        fitbit_client = FakeFitbitClient({pending_user_id: [{"steps": {"count": 2500}}]})

        with _sqlalchemy_session(database_url) as session:
            service = RequestFulfillmentService(
                repository=FeatureRequestRepository(session=session),
                fitbit_client=fitbit_client,
            )
            stats = service.process_pending_requests()

        assert stats.processed == 1
        assert stats.fulfilled == 1
        assert fitbit_client.calls_by_user.get(canceled_user_id, 0) == 0

        with psycopg.connect(database_url) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT status, "featureId"
                    FROM requests
                    WHERE id = %s
                    """,
                    (pending_request_id,),
                )
                pending_row = cursor.fetchone()
                cursor.execute(
                    """
                    SELECT status, "featureId"
                    FROM requests
                    WHERE id = %s
                    """,
                    (canceled_request_id,),
                )
                canceled_row = cursor.fetchone()
                cursor.execute(
                    """
                    SELECT COUNT(*)
                    FROM features
                    WHERE "userId" = %s
                    """,
                    (pending_user_id,),
                )
                pending_feature_count = cursor.fetchone()[0]
                cursor.execute(
                    """
                    SELECT COUNT(*)
                    FROM features
                    WHERE "userId" = %s
                    """,
                    (canceled_user_id,),
                )
                canceled_feature_count = cursor.fetchone()[0]

        assert pending_row is not None
        assert pending_row[0] == "fulfilled"
        assert pending_row[1] is not None
        assert canceled_row == ("canceled", None)
        assert pending_feature_count == 1
        assert canceled_feature_count == 0


def test_request_processing_is_idempotent() -> None:
    user_id = "00000000-0000-0000-0000-00000000ee04"
    request_id = "req_idempotent"

    with _temporary_database() as database_url:
        _run_alembic_upgrade(database_url=database_url)
        _insert_request(
            database_url=database_url,
            request_id=request_id,
            user_id=user_id,
            created_at=1700000000,
            status="pending",
            source="phone",
            feature_id=None,
        )

        fitbit_client = FakeFitbitClient({user_id: [{"steps": {"count": 123}}]})

        with _sqlalchemy_session(database_url) as session:
            service = RequestFulfillmentService(
                repository=FeatureRequestRepository(session=session),
                fitbit_client=fitbit_client,
                backoff_seconds=(0.001, 0.001, 0.001),
                sleep_func=lambda _: None,
            )
            first_outcome = service.process_request(request_id)
            second_outcome = service.process_request(request_id)

        assert first_outcome == "fulfilled"
        assert second_outcome == "skipped"
        assert fitbit_client.calls_by_user[user_id] == 1

        with psycopg.connect(database_url) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT COUNT(*)
                    FROM features
                    WHERE "userId" = %s
                    """,
                    (user_id,),
                )
                feature_count = cursor.fetchone()[0]
                cursor.execute(
                    """
                    SELECT id
                    FROM features
                    WHERE "userId" = %s
                    ORDER BY "createdAt" DESC
                    LIMIT 1
                    """,
                    (user_id,),
                )
                feature_row = cursor.fetchone()
                cursor.execute(
                    """
                    SELECT status, "featureId"
                    FROM requests
                    WHERE id = %s
                    """,
                    (request_id,),
                )
                request_row = cursor.fetchone()

        assert feature_count == 1
        assert feature_row is not None
        assert request_row is not None
        assert request_row[0] == "fulfilled"
        assert request_row[1] == feature_row[0]


def test_slow_fetch_completes_without_service_level_timeout_retry() -> None:
    user_id = "00000000-0000-0000-0000-00000000ee05"
    request_id = "req_timeout"

    def slow_payload() -> dict[str, Any]:
        time.sleep(0.05)
        return {"steps": {"count": 10}}

    with _temporary_database() as database_url:
        _run_alembic_upgrade(database_url=database_url)
        _insert_request(
            database_url=database_url,
            request_id=request_id,
            user_id=user_id,
            created_at=1700000000,
            status="pending",
            source="phone",
            feature_id=None,
        )

        fitbit_client = FakeFitbitClient(
            {
                user_id: [
                    slow_payload,
                    {"steps": {"count": 10}},
                ]
            }
        )

        with _sqlalchemy_session(database_url) as session:
            service = RequestFulfillmentService(
                repository=FeatureRequestRepository(session=session),
                fitbit_client=fitbit_client,
                timeout_seconds=0.01,
                backoff_seconds=(0.001, 0.001, 0.001),
                sleep_func=lambda _: None,
            )
            stats = service.process_pending_requests()

        assert stats.fulfilled == 1
        assert fitbit_client.calls_by_user[user_id] == 1


def test_fulfillment_succeeds_when_signal_fetcher_marks_missing_blob() -> None:
    user_id = "00000000-0000-0000-0000-00000000ee06"
    request_id = "req_missing_signal_blob"

    with _temporary_database() as database_url:
        _run_alembic_upgrade(database_url=database_url)
        _insert_request(
            database_url=database_url,
            request_id=request_id,
            user_id=user_id,
            created_at=1700000000,
            status="pending",
            source="phone",
            feature_id=None,
        )

        fitbit_client = FakeFitbitClient(
            {
                user_id: [
                    {
                        "steps": {"count": 2500},
                        "hrv": {
                            "__missing": True,
                            "reason": "not_found",
                            "raw_status": 404,
                            "payload": {},
                        },
                    }
                ]
            }
        )

        with _sqlalchemy_session(database_url) as session:
            service = RequestFulfillmentService(
                repository=FeatureRequestRepository(session=session),
                fitbit_client=fitbit_client,
            )
            outcome = service.process_request(request_id)

        assert outcome == "fulfilled"
        with psycopg.connect(database_url) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT data
                    FROM features
                    WHERE "userId" = %s
                    """,
                    (user_id,),
                )
                feature_row = cursor.fetchone()
        assert feature_row is not None
        parsed_payload = json.loads(feature_row[0])
        assert parsed_payload["steps"] == {"count": 2500}
        assert "missing_hrv" in parsed_payload["notes"]


def test_fulfillment_handles_malformed_signal_payload_with_partial_note() -> None:
    user_id = "00000000-0000-0000-0000-00000000ee07"
    request_id = "req_malformed_signal_blob"

    with _temporary_database() as database_url:
        _run_alembic_upgrade(database_url=database_url)
        _insert_request(
            database_url=database_url,
            request_id=request_id,
            user_id=user_id,
            created_at=1700000000,
            status="pending",
            source="phone",
            feature_id=None,
        )

        fitbit_client = FakeFitbitClient(
            {
                user_id: [
                    {
                        "steps": {"count": 1800},
                        "spo2": {
                            "__missing": False,
                            "reason": None,
                            "raw_status": 200,
                            "payload": {"spo2": [{"value": {"avg": 97.8}}]},
                        },
                    }
                ]
            }
        )

        with _sqlalchemy_session(database_url) as session:
            service = RequestFulfillmentService(
                repository=FeatureRequestRepository(session=session),
                fitbit_client=fitbit_client,
            )
            outcome = service.process_request(request_id)

        assert outcome == "fulfilled"
        with psycopg.connect(database_url) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT data
                    FROM features
                    WHERE "userId" = %s
                    """,
                    (user_id,),
                )
                feature_row = cursor.fetchone()
        assert feature_row is not None
        parsed_payload = json.loads(feature_row[0])
        assert parsed_payload["steps"] == {"count": 1800}
        assert parsed_payload["spo2"]["avg_spo2"] == 97.8
        assert "partial_spo2" in parsed_payload["notes"]


def test_fulfillment_creates_label_from_request_client_mood() -> None:
    user_id = "00000000-0000-0000-0000-00000000ee10"
    request_id = "req_auto_label_on_fulfill"

    with _temporary_database() as database_url:
        _run_alembic_upgrade(database_url=database_url)
        _insert_request(
            database_url=database_url,
            request_id=request_id,
            user_id=user_id,
            created_at=1700000300,
            status="pending",
            source="phone",
            feature_id=None,
            client_features_json=json.dumps(
                {
                    "moodCategory": "calm",
                    "moodEmotion": "Relaxed",
                    "stress": 4,
                    "extra": {"labels": [{"note": "synthetic only"}]},
                }
            ),
        )

        fitbit_client = FakeFitbitClient({user_id: [{"steps": {"count": 1400}}]})

        with _sqlalchemy_session(database_url) as session:
            service = RequestFulfillmentService(
                repository=FeatureRequestRepository(session=session),
                fitbit_client=fitbit_client,
            )
            outcome = service.process_request(request_id)

        assert outcome == "fulfilled"
        with psycopg.connect(database_url) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT "featureId", status
                    FROM requests
                    WHERE id = %s
                    """,
                    (request_id,),
                )
                request_row = cursor.fetchone()
                assert request_row is not None
                feature_id = request_row[0]
                assert request_row[1] == "fulfilled"
                assert feature_id is not None

                cursor.execute(
                    """
                    SELECT "featureId", "requestId", category, "emotionWord"
                    FROM labels
                    WHERE "requestId" = %s
                    """,
                    (request_id,),
                )
                labels = cursor.fetchall()
                cursor.execute("SELECT data FROM features WHERE id = %s", (feature_id,))
                data = cursor.fetchone()[0]

        assert len(labels) == 1
        assert labels[0] == (feature_id, request_id, "calm", "Relaxed")
        assert json.loads(data)["steps"] == {"count": 1400}
        for text in ("moodCategory", "moodEmotion", '"stress"', "Relaxed", "synthetic only"):
            assert text not in data


class _temporary_database:
    def __enter__(self) -> str:
        base_database_url = os.getenv("DATABASE_URL", "").strip()
        if not base_database_url:
            raise RuntimeError("DATABASE_URL is required for request fulfillment tests.")

        parsed_url = make_url(base_database_url)
        if not parsed_url.database:
            raise RuntimeError("DATABASE_URL must include a database name.")

        self._temp_database = f"mood_fulfillment_{uuid.uuid4().hex[:8]}"
        self._admin_url = parsed_url.set(database="postgres").render_as_string(hide_password=False)
        self._temp_url = parsed_url.set(database=self._temp_database).render_as_string(
            hide_password=False
        )

        with psycopg.connect(self._admin_url, autocommit=True) as connection:
            connection.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
                    sql.Identifier(self._temp_database)
                )
            )
            connection.execute(
                sql.SQL("CREATE DATABASE {}").format(sql.Identifier(self._temp_database))
            )

        return self._temp_url

    def __exit__(self, exc_type, exc, tb) -> None:
        with psycopg.connect(self._admin_url, autocommit=True) as connection:
            connection.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
                    sql.Identifier(self._temp_database)
                )
            )


def _run_alembic_upgrade(*, database_url: str) -> None:
    env = os.environ.copy()
    env["DATABASE_URL"] = database_url
    subprocess.run(
        [
            sys.executable,
            "-m",
            "alembic",
            "-c",
            str(ALEMBIC_CONFIG),
            "upgrade",
            "head",
        ],
        check=True,
        cwd=ROOT_DIR,
        env=env,
    )


class _sqlalchemy_session:
    def __init__(self, database_url: str) -> None:
        self._database_url = database_url
        self._session: Session | None = None
        self._engine = None

    def __enter__(self) -> Session:
        sqlalchemy_url = to_sqlalchemy_database_url(self._database_url)
        self._engine = create_engine(sqlalchemy_url, pool_pre_ping=True)
        session_factory = sessionmaker(
            bind=self._engine,
            autocommit=False,
            autoflush=False,
            expire_on_commit=False,
        )
        self._session = session_factory()
        return self._session

    def __exit__(self, exc_type, exc, tb) -> None:
        assert self._session is not None
        self._session.close()
        assert self._engine is not None
        self._engine.dispose()


def _insert_request(
    *,
    database_url: str,
    request_id: str,
    user_id: str,
    created_at: int,
    status: str,
    source: str,
    feature_id: str | None,
    client_features_json: str | None = None,
) -> None:
    with psycopg.connect(database_url) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO requests (
                    id,
                    "userId",
                    "createdAt",
                    status,
                    source,
                    "featureId",
                    "clientFeatures"
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    request_id,
                    user_id,
                    created_at,
                    status,
                    source,
                    feature_id,
                    client_features_json,
                ),
            )
        connection.commit()
