"""Full-text search over note text and card questions."""

import re
import sqlite3
from pathlib import Path

from repositories import open_connection

from .schemas import CardSearchResult, SearchResult, SearchResults


def initialize_search(connection: sqlite3.Connection) -> None:
    initialized = "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'notes_fts'"
    if connection.execute(initialized).fetchone():
        return

    # The API and worker can open the same old database at the same time.
    connection.execute("BEGIN IMMEDIATE")
    if connection.execute(initialized).fetchone():
        return

    for statement in (
        "CREATE VIRTUAL TABLE notes_fts USING fts5(title, body)",
        "CREATE VIRTUAL TABLE cards_fts USING fts5(question)",
        # Index the displayed text, not the keys and escape sequences in the stored JSON.
        """CREATE VIEW note_search_text AS
            SELECT id, title, CASE WHEN json_valid(content) THEN coalesce((
                SELECT group_concat(atom, ' ') FROM json_tree(notes.content) WHERE type = 'text'
            ), '') ELSE content END AS body
            FROM notes""",
        """CREATE TRIGGER notes_fts_insert AFTER INSERT ON notes BEGIN
            INSERT INTO notes_fts(rowid, title, body)
            SELECT id, title, body FROM note_search_text WHERE id = new.id;
        END""",
        """CREATE TRIGGER notes_fts_update AFTER UPDATE OF id, title, content ON notes BEGIN
            DELETE FROM notes_fts WHERE rowid = old.id;
            INSERT INTO notes_fts(rowid, title, body)
            SELECT id, title, body FROM note_search_text WHERE id = new.id;
        END""",
        """CREATE TRIGGER notes_fts_delete AFTER DELETE ON notes BEGIN
            DELETE FROM notes_fts WHERE rowid = old.id;
        END""",
        """CREATE TRIGGER cards_fts_insert AFTER INSERT ON cards BEGIN
            INSERT INTO cards_fts(rowid, question) VALUES (new.id, new.question);
        END""",
        """CREATE TRIGGER cards_fts_update AFTER UPDATE OF id, question ON cards BEGIN
            DELETE FROM cards_fts WHERE rowid = old.id;
            INSERT INTO cards_fts(rowid, question) VALUES (new.id, new.question);
        END""",
        """CREATE TRIGGER cards_fts_delete AFTER DELETE ON cards BEGIN
            DELETE FROM cards_fts WHERE rowid = old.id;
        END""",
        "INSERT INTO notes_fts(rowid, title, body) SELECT id, title, body FROM note_search_text",
        "INSERT INTO cards_fts(rowid, question) SELECT id, question FROM cards",
    ):
        connection.execute(statement)


def search(database_path: Path, query: str) -> SearchResults:
    if len(query.strip()) < 2:
        return SearchResults(notes=[], cards=[])
    match = " ".join(f'"{word}"*' for word in re.findall(r"[^\W_]+", query))
    if not match:
        return SearchResults(notes=[], cards=[])

    with open_connection(database_path) as connection:
        connection.row_factory = sqlite3.Row
        notes = connection.execute(
            """
            SELECT n.id, n.title, n.subject, snippet(notes_fts, -1, '', '', '…', 18) AS snippet
            FROM notes_fts JOIN notes n ON n.id = notes_fts.rowid
            WHERE notes_fts MATCH ?
            ORDER BY rank LIMIT 20
            """,
            (match,),
        ).fetchall()
        cards = connection.execute(
            """
            SELECT c.id, d.id AS deck_id, d.name AS title, d.subject,
                   snippet(cards_fts, 0, '', '', '…', 18) AS snippet
            FROM cards_fts JOIN cards c ON c.id = cards_fts.rowid
            JOIN decks d ON d.id = c.deck_id
            WHERE cards_fts MATCH ?
            ORDER BY rank LIMIT 20
            """,
            (match,),
        ).fetchall()
    return SearchResults(
        notes=[SearchResult(**dict(row)) for row in notes],
        cards=[CardSearchResult(**dict(row)) for row in cards],
    )
