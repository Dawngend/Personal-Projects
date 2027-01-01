"""SQLite persistence for API-only modules, jobs, and resumable quiz sessions."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
import json
from pathlib import Path
import sqlite3
from typing import Any
from uuid import uuid4

from repositories import open_connection

from . import study
from .search import initialize_search


@dataclass(frozen=True)
class ChatMessageRow:
    id: str
    module_id: str
    role: str
    content: str
    created_at: str


@dataclass(frozen=True)
class StoredModule:
    id: str
    filename: str
    stored_filename: str
    media_type: str
    size_bytes: int
    content_hash: str
    extraction_status: str


class ApiRepository:
    """Store API data and resumable study sessions beside the deck/card schema."""

    def __init__(self, database_path: str | Path) -> None:
        self.database_path = Path(database_path)
        self._initialize()

    def _connection(self):
        return open_connection(self.database_path)

    def ping(self) -> bool:
        try:
            with self._connection() as connection:
                return connection.execute("SELECT 1").fetchone() == (1,)
        except sqlite3.Error:
            return False

    def _initialize(self) -> None:
        with self._connection() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS modules (
                    id TEXT PRIMARY KEY, filename TEXT NOT NULL, stored_filename TEXT NOT NULL,
                    media_type TEXT NOT NULL, size_bytes INTEGER NOT NULL, content_hash TEXT NOT NULL UNIQUE,
                    extraction_status TEXT NOT NULL DEFAULT 'pending', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS generation_jobs (
                    id TEXT PRIMARY KEY, deck_name TEXT NOT NULL, subject TEXT NOT NULL, module_ids TEXT NOT NULL,
                    question_style TEXT NOT NULL, total_questions INTEGER NOT NULL, status TEXT NOT NULL,
                    stage TEXT NOT NULL, progress INTEGER NOT NULL DEFAULT 0, message TEXT,
                    cards_received INTEGER NOT NULL DEFAULT 0, cards_valid INTEGER NOT NULL DEFAULT 0,
                    deck_id INTEGER, error TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    include_subject_memory INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS notes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL,
                    subject TEXT NOT NULL, module_ids TEXT NOT NULL, content TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS note_jobs (
                    id TEXT PRIMARY KEY, title TEXT NOT NULL, subject TEXT NOT NULL,
                    module_ids TEXT NOT NULL, depth TEXT NOT NULL, status TEXT NOT NULL,
                    stage TEXT NOT NULL, progress INTEGER NOT NULL DEFAULT 0, message TEXT,
                    sections_received INTEGER NOT NULL DEFAULT 0,
                    sections_valid INTEGER NOT NULL DEFAULT 0, note_id INTEGER, error TEXT,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    include_subject_memory INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS quiz_sessions (
                    id TEXT PRIMARY KEY, deck_id INTEGER NOT NULL, mode TEXT NOT NULL, card_order TEXT NOT NULL,
                    current_index INTEGER NOT NULL DEFAULT 0, completed INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS quiz_attempts (
                    session_id TEXT NOT NULL, card_id INTEGER NOT NULL, status TEXT NOT NULL,
                    wrong_count INTEGER NOT NULL DEFAULT 0, revealed INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (session_id, card_id)
                );
                CREATE TABLE IF NOT EXISTS chat_messages (
                    id TEXT PRIMARY KEY, module_id TEXT NOT NULL, role TEXT NOT NULL,
                    content TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (module_id) REFERENCES modules (id)
                );
                """
            )
            # Additive migration: CREATE TABLE IF NOT EXISTS never alters an
            # existing table, so a database created before the poison-job
            # ceiling has no attempts column and every claim would raise.
            columns = {
                row[1] for row in connection.execute("PRAGMA table_info(generation_jobs)")
            }
            if "attempts" not in columns:
                # Same startup race as repositories.py's module_ids migration: two
                # containers can both see the column missing and both ALTER, so the
                # loser's "duplicate column name" must be swallowed, not raised.
                try:
                    connection.execute(
                        "ALTER TABLE generation_jobs ADD COLUMN attempts INTEGER NOT NULL DEFAULT 0"
                    )
                except sqlite3.OperationalError as error:
                    if "duplicate column name" not in str(error):
                        raise
            # Persist the last attempted queue position to distinguish in-card
            # retries from returns after restart; NULL preserves legacy history.
            attempt_columns = {
                row[1] for row in connection.execute("PRAGMA table_info(quiz_attempts)")
            }
            if "pass_index" not in attempt_columns:
                try:
                    connection.execute(
                        "ALTER TABLE quiz_attempts ADD COLUMN pass_index INTEGER"
                    )
                except sqlite3.OperationalError as error:
                    if "duplicate column name" not in str(error):
                        raise
            for table in ("generation_jobs", "note_jobs"):
                job_columns = {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
                if "include_subject_memory" not in job_columns:
                    try:
                        connection.execute(
                            f"ALTER TABLE {table} ADD COLUMN include_subject_memory INTEGER NOT NULL DEFAULT 0"
                        )
                    except sqlite3.OperationalError as error:
                        if "duplicate column name" not in str(error):
                            raise
            initialize_search(connection)

    def list_modules(self) -> list[StoredModule]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT id, filename, stored_filename, media_type, size_bytes, content_hash, extraction_status "
                "FROM modules ORDER BY created_at DESC"
            ).fetchall()
        return [StoredModule(*row) for row in rows]

    def get_module(self, module_id: str) -> StoredModule | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT id, filename, stored_filename, media_type, size_bytes, content_hash, extraction_status "
                "FROM modules WHERE id = ?", (module_id,)
            ).fetchone()
        return StoredModule(*row) if row else None

    def get_module_by_hash(self, content_hash: str) -> StoredModule | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT id, filename, stored_filename, media_type, size_bytes, content_hash, extraction_status "
                "FROM modules WHERE content_hash = ?", (content_hash,)
            ).fetchone()
        return StoredModule(*row) if row else None

    def create_module(self, filename: str, stored_filename: str, media_type: str, size_bytes: int, content_hash: str) -> StoredModule:
        module = StoredModule(f"mod_{uuid4().hex}", filename, stored_filename, media_type, size_bytes, content_hash, "pending")
        with self._connection() as connection:
            connection.execute(
                "INSERT INTO modules (id, filename, stored_filename, media_type, size_bytes, content_hash, extraction_status) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (module.id, module.filename, module.stored_filename, module.media_type, module.size_bytes, module.content_hash, module.extraction_status),
            )
        return module

    def create_job(self, payload: Any, *, max_active_jobs: int | None = None) -> str | None:
        fields = (
            payload.deck_name, payload.subject, json.dumps(payload.module_ids),
            payload.question_style, payload.total_questions, int(payload.include_subject_memory),
        )
        with self._connection() as connection:
            # Lock before looking up a match so concurrent submits cannot both insert.
            connection.execute("BEGIN IMMEDIATE")
            match = connection.execute(
                "SELECT id FROM generation_jobs WHERE status IN ('queued', 'running') "
                "AND deck_name = ? AND subject = ? AND module_ids = ? "
                "AND question_style = ? AND total_questions = ? AND include_subject_memory = ? LIMIT 1",
                fields,
            ).fetchone()
            if match:
                return match[0]
            job_id = f"gen_{uuid4().hex}"
            cursor = connection.execute(
                "INSERT INTO generation_jobs (id, deck_name, subject, module_ids, question_style, total_questions, include_subject_memory, status, stage) "
                "SELECT ?, ?, ?, ?, ?, ?, ?, 'queued', 'queued' "
                "WHERE ? IS NULL OR (SELECT COUNT(*) FROM generation_jobs WHERE status IN ('queued', 'running')) < ?",
                (job_id, *fields, max_active_jobs, max_active_jobs),
            )
        return job_id if cursor.rowcount else None

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute("SELECT * FROM generation_jobs WHERE id = ?", (job_id,)).fetchone()
        return dict(row) if row else None

    #: How many times one job may be claimed before it is treated as poison.
    #: Reclaiming 'running' jobs is what makes a worker restart resume work, but
    #: without a ceiling a job that reliably kills the worker (an OCR-heavy PDF
    #: exceeding mem_limit 480m, say) is re-claimed forever. It is also always
    #: the OLDEST row, so it blocks every later job while the worker restarts in
    #: a loop and its health endpoint keeps answering: the queue is dead and
    #: every check stays green.
    MAX_JOB_ATTEMPTS = 3

    def claim_next_job(self) -> dict[str, Any] | None:
        """Atomically claim work; running jobs are reclaimed after a process restart."""
        with self._connection() as connection:
            connection.row_factory = sqlite3.Row
            # Idle polling must not acquire a write lock. Recheck under the lock below.
            if not connection.execute(
                "SELECT 1 FROM generation_jobs WHERE status IN ('queued', 'running') LIMIT 1"
            ).fetchone():
                return None
            # Serialize the claim: two workers must not take the same row.
            if not connection.in_transaction:
                connection.execute("BEGIN IMMEDIATE")
            while True:
                row = connection.execute(
                    "SELECT id, attempts FROM generation_jobs"
                    " WHERE status IN ('queued', 'running') ORDER BY created_at LIMIT 1"
                ).fetchone()
                if not row:
                    return None

                if row["attempts"] >= self.MAX_JOB_ATTEMPTS:
                    connection.execute(
                        "UPDATE generation_jobs SET status = 'failed', stage = 'failed',"
                        " message = ?, error = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                        (
                            "Generation failed repeatedly and was stopped",
                            f"Job was claimed {row['attempts']} times without completing. "
                            "It is treated as poison so the queue can continue.",
                            row["id"],
                        ),
                    )
                    continue

                connection.execute(
                    "UPDATE generation_jobs SET status = 'running', stage = 'extracting',"
                    " message = 'Preparing uploaded modules', attempts = attempts + 1,"
                    " updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (row["id"],),
                )
                claimed = connection.execute(
                    "SELECT * FROM generation_jobs WHERE id = ?", (row["id"],)
                ).fetchone()
                return dict(claimed)

    def update_job(self, job_id: str, **fields: Any) -> None:
        if not fields:
            return
        fields["updated_at"] = "CURRENT_TIMESTAMP"
        assignments = ", ".join(f"{key} = {value}" if key == "updated_at" else f"{key} = ?" for key, value in fields.items())
        values = [value for key, value in fields.items() if key != "updated_at"] + [job_id]
        with self._connection() as connection:
            connection.execute(f"UPDATE generation_jobs SET {assignments} WHERE id = ?", values)

    def create_note_job(self, payload: Any, *, max_active_jobs: int | None = None) -> str | None:
        fields = (
            payload.title, payload.subject, json.dumps(payload.module_ids), payload.depth,
            int(payload.include_subject_memory),
        )
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            match = connection.execute(
                "SELECT id FROM note_jobs WHERE status IN ('queued', 'running') "
                "AND title = ? AND subject = ? AND module_ids = ? AND depth = ? AND include_subject_memory = ? LIMIT 1",
                fields,
            ).fetchone()
            if match:
                return match[0]
            job_id = f"notejob_{uuid4().hex}"
            cursor = connection.execute(
                "INSERT INTO note_jobs (id, title, subject, module_ids, depth, include_subject_memory, status, stage) "
                "SELECT ?, ?, ?, ?, ?, ?, 'queued', 'queued' "
                "WHERE ? IS NULL OR (SELECT COUNT(*) FROM note_jobs WHERE status IN ('queued', 'running')) < ?",
                (job_id, *fields, max_active_jobs, max_active_jobs),
            )
        return job_id if cursor.rowcount else None

    def get_note_job(self, job_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute("SELECT * FROM note_jobs WHERE id = ?", (job_id,)).fetchone()
        return dict(row) if row else None

    def claim_next_note_job(self) -> dict[str, Any] | None:
        """Atomically claim note work and stop poison jobs from blocking the queue."""
        with self._connection() as connection:
            connection.row_factory = sqlite3.Row
            # Keep restart recovery eligible without taking a write lock while idle.
            if not connection.execute(
                "SELECT 1 FROM note_jobs WHERE status IN ('queued', 'running') LIMIT 1"
            ).fetchone():
                return None
            if not connection.in_transaction:
                connection.execute("BEGIN IMMEDIATE")
            while True:
                row = connection.execute(
                    "SELECT id, attempts FROM note_jobs"
                    " WHERE status IN ('queued', 'running') ORDER BY created_at LIMIT 1"
                ).fetchone()
                if not row:
                    return None
                if row["attempts"] >= self.MAX_JOB_ATTEMPTS:
                    connection.execute(
                        "UPDATE note_jobs SET status = 'failed', stage = 'failed',"
                        " message = ?, error = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                        (
                            "Note generation failed repeatedly and was stopped",
                            f"Job was claimed {row['attempts']} times without completing. "
                            "It is treated as poison so the queue can continue.",
                            row["id"],
                        ),
                    )
                    continue
                connection.execute(
                    "UPDATE note_jobs SET status = 'running', stage = 'extracting',"
                    " message = 'Preparing uploaded modules', attempts = attempts + 1,"
                    " updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (row["id"],),
                )
                claimed = connection.execute(
                    "SELECT * FROM note_jobs WHERE id = ?", (row["id"],)
                ).fetchone()
                return dict(claimed)

    def update_note_job(self, job_id: str, **fields: Any) -> None:
        if not fields:
            return
        fields["updated_at"] = "CURRENT_TIMESTAMP"
        assignments = ", ".join(
            f"{key} = {value}" if key == "updated_at" else f"{key} = ?"
            for key, value in fields.items()
        )
        values = [value for key, value in fields.items() if key != "updated_at"] + [job_id]
        with self._connection() as connection:
            connection.execute(f"UPDATE note_jobs SET {assignments} WHERE id = ?", values)

    def create_note(
        self, title: str, subject: str, module_ids: list[str], content: dict[str, Any]
    ) -> int:
        with self._connection() as connection:
            cursor = connection.execute(
                "INSERT INTO notes (title, subject, module_ids, content) VALUES (?, ?, ?, ?)",
                (title, subject, json.dumps(module_ids), json.dumps(content)),
            )
            return int(cursor.lastrowid)

    def list_notes(self) -> list[dict[str, Any]]:
        with self._connection() as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                "SELECT id, title, subject, module_ids, created_at, updated_at "
                "FROM notes ORDER BY created_at DESC, id DESC"
            ).fetchall()
        return [dict(row) for row in rows]

    def get_note(self, note_id: int) -> dict[str, Any] | None:
        with self._connection() as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()
        return dict(row) if row else None

    def delete_note(self, note_id: int) -> bool:
        with self._connection() as connection:
            cursor = connection.execute("DELETE FROM notes WHERE id = ?", (note_id,))
            return cursor.rowcount > 0

    def create_session(self, deck_id: int, mode: str, card_ids: list[int]) -> str:
        session_id = f"quiz_{uuid4().hex}"
        with self._connection() as connection:
            connection.execute(
                "INSERT INTO quiz_sessions (id, deck_id, mode, card_order) VALUES (?, ?, ?, ?)",
                (session_id, deck_id, mode, json.dumps(card_ids)),
            )
        return session_id

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute("SELECT * FROM quiz_sessions WHERE id = ?", (session_id,)).fetchone()
        return dict(row) if row else None

    def missed_card_ids(self, session_id: str, deck_id: int) -> list[int]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT a.card_id FROM quiz_attempts a JOIN cards c ON c.id = a.card_id "
                "WHERE a.session_id = ? AND a.wrong_count > 0 AND c.deck_id = ?",
                (session_id, deck_id),
            )
            return [row[0] for row in rows]

    def advance(self, session_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            connection.row_factory = sqlite3.Row
            session = connection.execute("SELECT * FROM quiz_sessions WHERE id = ?", (session_id,)).fetchone()
            if not session:
                return None
            order = json.loads(session["card_order"])
            next_index = min(session["current_index"] + 1, len(order))
            connection.execute(
                "UPDATE quiz_sessions SET current_index = ?, completed = ? WHERE id = ?",
                (next_index, int(next_index >= len(order)), session_id),
            )
            updated = connection.execute("SELECT * FROM quiz_sessions WHERE id = ?", (session_id,)).fetchone()
        return dict(updated)

    def record_attempt(self, session_id: str, card_id: int, correct: bool, *, revealed: bool = False) -> bool:
        """Schedule once per pass; retain one lifetime miss per card/session."""
        with self._connection() as connection:
            # Lock before reading: concurrent first submits must not double-insert,
            # count two misses, schedule twice, or append two return passes.
            if not connection.in_transaction:
                connection.execute("BEGIN IMMEDIATE")
            session = connection.execute(
                "SELECT current_index, card_order, completed FROM quiz_sessions WHERE id = ?",
                (session_id,),
            ).fetchone()
            index = session[0] if session else 0
            order = json.loads(session[1]) if session else []
            if session and (session[2] or index >= len(order) or order[index] != card_id):
                return False
            row = connection.execute(
                "SELECT status, wrong_count, revealed, pass_index FROM quiz_attempts "
                "WHERE session_id = ? AND card_id = ?",
                (session_id, card_id),
            ).fetchone()
            # NULL denotes a pre-upgrade attempt in its original, unique pass.
            first_in_pass = row is None or (row[3] is not None and row[3] != index)
            # A late double-submit cannot undo a correct answer or reveal.
            if not first_in_pass and (row[0] == "correct" or (row[3] is None and row[2])):
                return False
            # A return right after the miss is answered with the answer still fresh,
            # so a correct answer there must not promote the card.
            straight_back = row is not None and row[3] is not None and row[3] == index - 1
            first_miss = not correct and (row is None or row[1] == 0)
            self._save_attempt(connection, session_id, card_id, correct, revealed, index)
            if first_miss:
                connection.execute("UPDATE cards SET times_missed = times_missed + 1 WHERE id = ?", (card_id,))
            if first_in_pass and not (correct and straight_back):
                self._schedule_card(connection, card_id, correct)
                if not correct and session:
                    self._requeue_card(connection, session_id, card_id, order)
        return first_miss

    @staticmethod
    def _save_attempt(
        connection: sqlite3.Connection, session_id: str, card_id: int,
        correct: bool, revealed: bool, index: int,
    ) -> None:
        connection.execute(
            "INSERT INTO quiz_attempts (session_id, card_id, status, wrong_count, revealed, pass_index) "
            "VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (session_id, card_id) DO UPDATE SET "
            "status = excluded.status, wrong_count = quiz_attempts.wrong_count + excluded.wrong_count, "
            "revealed = MAX(quiz_attempts.revealed, excluded.revealed), pass_index = excluded.pass_index",
            (session_id, card_id, "correct" if correct or revealed else "wrong", int(not correct), int(revealed), index),
        )

    @staticmethod
    def _requeue_card(
        connection: sqlite3.Connection, session_id: str, card_id: int, order: list[int],
    ) -> None:
        order.append(card_id)
        connection.execute(
            "UPDATE quiz_sessions SET card_order = ? WHERE id = ?",
            (json.dumps(order), session_id),
        )

    @staticmethod
    def _schedule_card(connection: sqlite3.Connection, card_id: int, correct: bool) -> None:
        row = connection.execute(
            "SELECT srs_box, srs_due, last_result FROM cards WHERE id = ?", (card_id,)
        ).fetchone()
        if row is None:
            return
        box, due, last_result = row
        today = study.today()
        if correct and last_result == "correct" and due is not None and due > today.isoformat():
            connection.execute("UPDATE cards SET last_result = 'correct' WHERE id = ?", (card_id,))
            return
        box = min(box + 1, 5) if correct else 1
        due = today + timedelta(days=study.BOX_INTERVALS[box])
        connection.execute(
            "UPDATE cards SET srs_box = ?, srs_due = ?, last_result = ? WHERE id = ?",
            (box, due.isoformat(), "correct" if correct else "wrong", card_id),
        )

    def attempt_for_current_card(self, session_id: str, card_id: int) -> dict[str, Any] | None:
        with self._connection() as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                "SELECT a.* FROM quiz_attempts a LEFT JOIN quiz_sessions s ON s.id = a.session_id "
                "WHERE a.session_id = ? AND a.card_id = ? "
                "AND (a.pass_index IS NULL OR a.pass_index = COALESCE(s.current_index, 0))",
                (session_id, card_id),
            ).fetchone()
        return dict(row) if row else None

    def list_chat_messages(self, module_id: str) -> list[ChatMessageRow]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT id, module_id, role, content, created_at FROM chat_messages"
                " WHERE module_id = ? ORDER BY created_at ASC, rowid ASC",
                (module_id,),
            ).fetchall()
        return [ChatMessageRow(*row) for row in rows]

    def append_chat_message(self, module_id: str, role: str, content: str) -> ChatMessageRow:
        message = ChatMessageRow(f"msg_{uuid4().hex}", module_id, role, content, "")
        with self._connection() as connection:
            connection.execute(
                "INSERT INTO chat_messages (id, module_id, role, content) VALUES (?, ?, ?, ?)",
                (message.id, module_id, role, content),
            )
            row = connection.execute(
                "SELECT id, module_id, role, content, created_at FROM chat_messages WHERE id = ?",
                (message.id,),
            ).fetchone()
        return ChatMessageRow(*row)

    def summary(self, session_id: str) -> dict[str, Any]:
        with self._connection() as connection:
            connection.row_factory = sqlite3.Row
            session = connection.execute("SELECT * FROM quiz_sessions WHERE id = ?", (session_id,)).fetchone()
            attempts = connection.execute(
                "SELECT a.*, c.question AS prompt FROM quiz_attempts a "
                "LEFT JOIN cards c ON c.id = a.card_id WHERE a.session_id = ?",
                (session_id,),
            ).fetchall()
        return {"session": dict(session), "attempts": [dict(row) for row in attempts]}
