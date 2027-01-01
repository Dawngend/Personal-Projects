"""Search the same note and card data stored by the API and legacy app."""

from contextlib import closing
import json
import sqlite3

from fastapi.testclient import TestClient
import pytest

from andyhub_api.main import create_app
from andyhub_api.persistence import ApiRepository
from andyhub_api.settings import Settings
from repositories import CardRepository, DeckRepository, NewCard


@pytest.fixture
def settings(tmp_path):
    return Settings(
        database_path=tmp_path / "reviewer.db",
        uploads_directory=tmp_path / "uploads",
        extraction_cache_directory=tmp_path / "cache",
        initialize_course_memory=False,
        start_generation_worker=False,
        owner_key="test-owner-key",
    )


def find(client, term):
    response = client.get("/api/v1/search", params={"q": term})
    assert response.status_code == 200, response.text
    return response.json()


def test_existing_rows_are_backfilled_on_open(settings):
    deck = DeckRepository(settings.database_path).create("Data review", "", "Databases")
    card = CardRepository(settings.database_path).add(
        deck.id, NewCard("problem", "Why does normalization matter?", "Reduce redundancy.")
    )
    with closing(sqlite3.connect(settings.database_path)) as db, db:
        db.execute("""
            CREATE TABLE notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL,
                subject TEXT NOT NULL, module_ids TEXT NOT NULL, content TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)
        db.execute(
            "INSERT INTO notes (title, subject, module_ids, content) VALUES (?, ?, '[]', ?)",
            ("Database design", "Databases", json.dumps({"sections": [{
                "heading": "Schema design",
                "summary": "opening context " * 40 + "A método for normalization reduces redundancy.",
            }]})),
        )

    for _ in range(2):
        with TestClient(create_app(settings)) as client:
            results = find(client, "normal")
            assert results["cards"] == [{
                "id": card.id, "deckId": deck.id, "title": "Data review", "subject": "Databases",
                "snippet": "Why does normalization matter?",
            }]
            note, = results["notes"]
            assert (note["id"], note["title"], note["subject"]) == (1, "Database design", "Databases")
            assert "método for normalization" in note["snippet"]
            assert "opening context " * 10 not in note["snippet"]
            assert find(client, "databa")["notes"][0]["id"] == 1
            assert find(client, "metodo")["notes"][0]["id"] == 1
            assert find(client, "summary")["notes"] == []


def test_notes_and_cards_are_indexed_on_insert_update_and_delete(settings):
    path = settings.database_path
    with TestClient(create_app(settings)) as client:
        deck = DeckRepository(path).create("ML review", "", "Machine Learning")
        note_id = ApiRepository(path).create_note("Variance", "ML", [], {"summary": "Batch training"})
        card = CardRepository(path).add(deck.id, NewCard("problem", "What changes variance?", "Noise"))
        results = find(client, "variance")
        assert [hit["id"] for hit in results["notes"]] == [note_id]
        assert [hit["id"] for hit in results["cards"]] == [card.id]

        with closing(sqlite3.connect(path)) as db, db:
            db.execute("UPDATE notes SET title = ?, content = ? WHERE id = ?", (
                "Regularization", json.dumps({"summary": "Dropout in neural networks"}), note_id,
            ))
            db.execute("UPDATE cards SET question = ? WHERE id = ?", ("How does dropout work?", card.id))
        assert find(client, "variance") == {"notes": [], "cards": []}
        assert find(client, "training") == {"notes": [], "cards": []}
        results = find(client, "dropout")
        assert [hit["title"] for hit in results["notes"]] == ["Regularization"]
        assert [hit["snippet"] for hit in results["cards"]] == ["How does dropout work?"]

        assert (
            client.delete(
                f"/api/v1/notes/{note_id}",
                headers={"X-AndyHub-Owner-Key": "test-owner-key"},
            ).status_code
            == 204
        )
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("DELETE FROM cards WHERE id = ?", (card.id,))
        assert find(client, "dropout") == {"notes": [], "cards": []}


def test_plain_words_never_search_answers(settings):
    with TestClient(create_app(settings)) as client:
        deck = DeckRepository(settings.database_path).create("Languages", "", "Programming")
        card = CardRepository(settings.database_path).add(
            deck.id, NewCard("problem", "Compare C++ and Java.", "privateanswer")
        )
        for term in ("C++", '"Java', "Java*", "-Java", "AND", "C++ AND \"Java\""):
            result, = find(client, term)["cards"]
            assert result["id"] == card.id
            assert set(result) == {"id", "deckId", "title", "subject", "snippet"}
            assert "privateanswer" not in result["snippet"]
        for term in ("", " J ", '"', "*", "-", '"*-', "privateanswer", "ava", "Java OR"):
            assert find(client, term) == {"notes": [], "cards": []}


def test_each_group_returns_only_its_best_twenty_matches(settings):
    with TestClient(create_app(settings)) as client:
        path = settings.database_path
        deck = DeckRepository(path).create("Data review", "", "Databases")
        notes = ApiRepository(path)
        cards = CardRepository(path)
        for index in range(24):
            notes.create_note(f"Topic {index}", "Databases", [], {"summary": "An overview of normalization"})
            cards.add(deck.id, NewCard("problem", f"What is a use of normalization in topic {index}?", "secret"))
        best_note = notes.create_note("Normalization", "Databases", [], {"summary": "Normalization"})
        best_card = cards.add(deck.id, NewCard("problem", "Normalization, normalization?", "secret"))

        results = find(client, "normal")
        assert len({hit["id"] for hit in results["notes"]}) == 20
        assert len({hit["id"] for hit in results["cards"]}) == 20
        assert results["notes"][0]["id"] == best_note
        assert results["cards"][0]["id"] == best_card.id
        assert "secret" not in json.dumps(results)
