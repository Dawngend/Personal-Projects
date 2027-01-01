"""Idle claims stay read-only; startup schema setup is once per DB path per process."""

import sqlite3
from types import SimpleNamespace

import pytest

from andyhub_api.persistence import ApiRepository
from repositories import open_connection


@pytest.fixture
def statements(monkeypatch):
    queries = []
    connect = sqlite3.connect

    def traced_connect(*args, **kwargs):
        connection = connect(*args, **kwargs)
        connection.set_trace_callback(queries.append)
        return connection

    monkeypatch.setattr(sqlite3, "connect", traced_connect)
    return queries


@pytest.fixture
def payload():
    return SimpleNamespace(
        deck_name="Deck", title="Notes", subject="Math", module_ids=[],
        question_style="mixed", total_questions=3, depth="standard",
        include_subject_memory=False,
    )


@pytest.mark.parametrize("kind", ["generation", "note"])
def test_idle_claim_opens_no_write_transaction(tmp_path, statements, payload, kind):
    repository = ApiRepository(tmp_path / "reviewer.db")
    create = repository.create_job if kind == "generation" else repository.create_note_job
    update = repository.update_job if kind == "generation" else repository.update_note_job
    claim = repository.claim_next_job if kind == "generation" else repository.claim_next_note_job
    for status in ("complete", "failed"):
        update(create(payload), status=status)
    statements.clear()

    assert claim() is None
    assert claim() is None

    assert not any(
        query.upper().startswith(("BEGIN", "INSERT", "UPDATE", "DELETE", "CREATE", "ALTER"))
        or "JOURNAL_MODE" in query.upper()
        for query in statements
    )


@pytest.mark.parametrize("kind", ["generation", "note"])
@pytest.mark.parametrize("status", ["queued", "running"])
def test_claim_still_takes_queued_and_interrupted_jobs(tmp_path, payload, kind, status):
    repository = ApiRepository(tmp_path / "reviewer.db")
    create = repository.create_job if kind == "generation" else repository.create_note_job
    update = repository.update_job if kind == "generation" else repository.update_note_job
    claim = repository.claim_next_job if kind == "generation" else repository.claim_next_note_job
    get = repository.get_job if kind == "generation" else repository.get_note_job
    job_id = create(payload)
    if status == "running":
        update(job_id, status=status, attempts=1)

    claimed = claim()

    assert claimed["id"] == job_id
    assert claimed["status"] == "running"
    assert claimed["stage"] == "extracting"
    assert claimed["attempts"] == (1 if status == "queued" else 2)
    assert get(job_id) == claimed


def test_schema_and_wal_setup_run_once_per_database_path(tmp_path, statements):
    for name in ("first.db", "second.db"):
        database_path = tmp_path / name
        statements.clear()
        for path in (database_path, str(database_path), tmp_path / "unused" / ".." / name):
            with open_connection(path) as connection:
                assert connection.execute("SELECT COUNT(*) FROM decks").fetchone() == (0,)
                assert connection.execute("PRAGMA journal_mode").fetchone() == ("wal",)
                assert connection.execute("PRAGMA busy_timeout").fetchone() == (5000,)
                assert connection.execute("PRAGMA foreign_keys").fetchone() == (1,)

        assert sum("CREATE TABLE IF NOT EXISTS decks" in query for query in statements) == 1
        assert sum(query == "PRAGMA journal_mode=WAL" for query in statements) == 1
