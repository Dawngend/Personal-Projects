"""Deterministic, temporary-database regressions for the study loop API."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, timedelta
import json
import sqlite3

from fastapi.testclient import TestClient
import pytest

from andyhub_api import study
from andyhub_api.persistence import ApiRepository
from andyhub_api.services import QuizService
from andyhub_api.main import create_app
from andyhub_api.settings import Settings
from repositories import CardRepository, DeckRepository, NewCard, initialize_schema


TODAY = date(2026, 12, 4)


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(study, "today", lambda: TODAY)
    settings = Settings(
        database_path=tmp_path / "reviewer.db",
        uploads_directory=tmp_path / "uploads",
        extraction_cache_directory=tmp_path / "cache",
        initialize_course_memory=False,
        start_generation_worker=False,
    )
    with TestClient(create_app(settings)) as client:
        yield client, settings


def make_deck(settings, name="Deck", count=1, card_type="multiple_choice", subject="Math"):
    options = {
        "multiple_choice": ["3", "4"],
        "enumeration": ["closure", "identity"],
        "problem": {"final_answer": "4", "solution_steps": ["Add two and two."]},
    }[card_type]
    answer = '["closure", "identity"]' if card_type == "enumeration" else "4"
    deck = DeckRepository(settings.database_path).create_with_cards(
        name, "module.pdf", subject,
        [NewCard(card_type, f"{name} question {index + 1}", answer, options) for index in range(count)],
    )
    return deck, CardRepository(settings.database_path).list_for_deck(deck.id)


def start(client, deck_id, mode="all"):
    response = client.post("/api/v1/quiz-sessions", json={"deckId": deck_id, "mode": mode})
    assert response.status_code == 200, response.text
    return response.json()


def answer(client, session, value="4"):
    card = session["card"]
    response = client.post(
        f"/api/v1/quiz-sessions/{session['id']}/answers",
        json={"cardId": card["id"], "answer": {"type": card["type"], "value": value}},
    )
    assert response.status_code == 200, response.text
    return response.json()


def advance(client, session):
    response = client.post(f"/api/v1/quiz-sessions/{session['id']}/advance")
    assert response.status_code == 200, response.text
    return response.json()


def set_state(settings, card_id, box, due, result, misses=0):
    with closing(sqlite3.connect(settings.database_path)) as connection:
        connection.execute(
            "UPDATE cards SET srs_box = ?, srs_due = ?, last_result = ?, times_missed = ? WHERE id = ?",
            (box, due, result, misses, card_id),
        )
        connection.commit()


def state(settings, card_id):
    with closing(sqlite3.connect(settings.database_path)) as connection:
        return connection.execute(
            "SELECT srs_box, srs_due, last_result FROM cards WHERE id = ?", (card_id,),
        ).fetchone()


def test_multiple_choice_options_shuffle_per_session(api):
    client, settings = api
    options = ["a", "b", "c", "d", "e", "f"]
    deck = DeckRepository(settings.database_path).create_with_cards(
        "Letters", "module.pdf", "English",
        [NewCard("multiple_choice", "Which letter comes after b?", "c", options)],
    )
    session = start(client, deck.id)
    url = f"/api/v1/quiz-sessions/{session['id']}"
    for _ in range(2):
        assert client.get(url).json()["card"]["options"] == session["card"]["options"]
    assert answer(client, session, "c")["correct"] is True

    orders = set()
    for _ in range(20):
        order = start(client, deck.id)["card"]["options"]
        assert sorted(order) == options
        orders.add(tuple(order))
    assert len(orders) >= 2

    preview = client.get(f"/api/v1/decks/{deck.id}?include=cards").json()
    assert preview["cards"][0]["options"] == options


def test_wrong_card_waits_behind_future_cards_and_first_try_return_schedules(api):
    client, settings = api
    deck, cards = make_deck(settings, count=3)
    session = start(client, deck.id)
    missed_id = session["card"]["id"]
    missed_prompt = session["card"]["question"]
    assert session["totalQuestions"] == 3
    assert session["requeued"] == 0

    assert answer(client, session, "3")["complete"] is False
    waiting = client.get(f"/api/v1/quiz-sessions/{session['id']}").json()
    assert waiting["card"]["id"] == missed_id
    assert waiting["totalQuestions"] == 4
    assert waiting["requeued"] == 1
    assert state(settings, missed_id) == (1, "2026-12-05", "wrong")

    # Further guesses in this occurrence neither enqueue nor schedule again.
    assert answer(client, session, "3")["correct"] is False
    assert answer(client, session)["complete"] is True
    assert state(settings, missed_id) == (1, "2026-12-05", "wrong")
    assert client.get(f"/api/v1/quiz-sessions/{session['id']}").json()["totalQuestions"] == 4

    seen = []
    for _ in range(2):
        session = advance(client, session)
        seen.append(session["card"]["id"])
        assert session["requeued"] == 1
        assert answer(client, session)["correct"] is True
    assert set(seen) == {card.id for card in cards} - {missed_id}

    session = advance(client, session)
    assert session["card"]["id"] == missed_id
    assert session["requeued"] == 0  # The current return is not waiting.
    assert session["complete"] is False
    assert answer(client, session)["correct"] is True
    assert state(settings, missed_id) == (1, "2026-12-05", "correct")
    session = advance(client, session)
    assert session["complete"] is True
    assert session["card"] is None
    assert session["totalQuestions"] == 4
    assert session["requeued"] == 0
    summary = client.get(f"/api/v1/quiz-sessions/{session['id']}/summary").json()
    assert summary["complete"] is True
    assert summary["attempted"] == 3
    assert summary["correct"] == 3
    assert summary["missedCards"] == [{"id": missed_id, "prompt": missed_prompt}]
    assert summary["missedCardIds"] == [missed_id]
    assert summary["revealedCardIds"] == []


def test_summary_counts_unique_cards_and_first_try_answers(api):
    client, settings = api
    deck, _ = make_deck(settings, count=4)
    session = start(client, deck.id)
    for _ in range(2):
        assert answer(client, session, "3")["correct"] is False
        assert answer(client, session)["correct"] is True
        session = advance(client, session)
    for _ in range(4):
        assert answer(client, session)["correct"] is True
        session = advance(client, session)

    summary = client.get(f"/api/v1/quiz-sessions/{session['id']}/summary").json()
    assert summary["complete"] is True
    assert summary["totalQuestions"] == 6
    assert summary["correct"] == 4
    assert summary["uniqueCards"] == 4
    assert summary["firstTryCorrect"] == 2


def test_a_card_keeps_returning_after_each_missed_pass(api):
    client, settings = api
    deck, cards = make_deck(settings)
    card_id = cards[0].id
    session = start(client, deck.id)
    for expected_total in (2, 3, 4):
        assert answer(client, session, "3")["correct"] is False
        waiting = client.get(f"/api/v1/quiz-sessions/{session['id']}").json()
        assert waiting["totalQuestions"] == expected_total
        assert waiting["requeued"] == 1
        assert answer(client, session)["complete"] is True
        assert state(settings, card_id) == (1, "2026-12-05", "wrong")
        session = advance(client, session)
        assert session["card"]["id"] == card_id
        assert session["requeued"] == 0
        assert session["complete"] is False
    assert answer(client, session)["correct"] is True
    assert state(settings, card_id) == (1, "2026-12-05", "wrong")
    session = advance(client, session)
    assert session["complete"] is True
    summary = client.get(f"/api/v1/quiz-sessions/{session['id']}/summary").json()
    assert summary["attempted"] == 1
    assert summary["correct"] == 1
    assert summary["totalQuestions"] == 4
    assert summary["missedCards"] == [{"id": card_id, "prompt": cards[0].question}]
    assert summary["missedCardIds"] == [card_id]


def test_queue_and_per_pass_resolution_survive_a_new_app(api):
    client, settings = api
    deck, cards = make_deck(settings, count=2)
    session = start(client, deck.id)
    missed_id = session["card"]["id"]
    answer(client, session, "3")
    answer(client, session)
    expected = client.get(f"/api/v1/quiz-sessions/{session['id']}").json()

    with TestClient(create_app(settings)) as reloaded:
        response = reloaded.get(f"/api/v1/quiz-sessions/{session['id']}")
        assert response.status_code == 200
        assert response.json() == expected
        session = advance(reloaded, expected)  # The resolved occurrence stayed resolved.
        assert session["card"]["id"] != missed_id
        assert answer(reloaded, session)["correct"] is True
        session = advance(reloaded, session)
        assert session["card"]["id"] == missed_id
        unresolved = reloaded.post(f"/api/v1/quiz-sessions/{session['id']}/advance")
        assert unresolved.status_code == 409
        assert unresolved.json()["error"]["code"] == "card_not_resolved"

    with TestClient(create_app(settings)) as reloaded:
        restored = reloaded.get(f"/api/v1/quiz-sessions/{session['id']}").json()
        assert restored == session
        assert answer(reloaded, restored)["correct"] is True
        assert state(settings, missed_id) == (1, "2026-12-05", "correct")
        assert advance(reloaded, restored)["complete"] is True


def test_new_cards_start_without_scheduling_or_answer_history(api):
    client, settings = api
    deck, cards = make_deck(settings, count=2)
    for card in cards:
        assert state(settings, card.id) == (0, None, None)
    detail = client.get(f"/api/v1/decks/{deck.id}")
    assert detail.status_code == 200, detail.text
    assert detail.json()["progress"] == {"new": 2, "learning": 0, "mastered": 0, "due": 0}


@pytest.mark.parametrize("initial_box,expected_box,days", [(0, 1, 1), (1, 2, 3), (2, 3, 7), (3, 4, 14), (4, 5, 30), (5, 5, 30)])
def test_first_try_correct_uses_capped_leitner_intervals(api, initial_box, expected_box, days):
    client, settings = api
    deck, cards = make_deck(settings)
    set_state(settings, cards[0].id, initial_box, "2026-12-01", "wrong", misses=8)
    session = start(client, deck.id)
    assert answer(client, session)["correct"] is True
    assert state(settings, cards[0].id) == (expected_box, (TODAY + timedelta(days=days)).isoformat(), "correct")
    assert client.get(f"/api/v1/quiz-sessions/{session['id']}").json()["requeued"] == 0
    assert advance(client, session)["complete"] is True


@pytest.mark.parametrize(
    "days_until_due,last_result,expected_box,expected_days",
    [
        (4, "correct", 3, 4),
        (4, "wrong", 3, 4),
        (0, "correct", 4, 14),
        (-1, "correct", 4, 14),
    ],
)
def test_correct_answer_skips_promotion_only_for_early_repeat(
    api, days_until_due, last_result, expected_box, expected_days
):
    client, settings = api
    deck, cards = make_deck(settings)
    card_id = cards[0].id
    due = TODAY + timedelta(days=days_until_due)
    set_state(settings, card_id, 3, due.isoformat(), last_result)

    session = start(client, deck.id, "all")
    assert answer(client, session)["correct"] is True
    expected_due = TODAY + timedelta(days=expected_days)
    assert state(settings, card_id) == (expected_box, expected_due.isoformat(), "correct")


@pytest.mark.parametrize("initial_box", [0, 3, 5])
@pytest.mark.parametrize("card_type,correct_value", [("multiple_choice", "4"), ("enumeration", "closure, identity"), ("problem", "4")])
def test_wrong_resets_box_and_in_card_correction_does_not_schedule(api, initial_box, card_type, correct_value):
    client, settings = api
    deck, cards = make_deck(settings, card_type=card_type)
    set_state(settings, cards[0].id, initial_box, "2027-01-01", "correct")
    session = start(client, deck.id)
    assert answer(client, session, "incorrect")["correct"] is False
    expected = (1, "2026-12-05", "wrong")
    assert state(settings, cards[0].id) == expected
    assert answer(client, session, "incorrect")["correct"] is False
    assert answer(client, session, correct_value)["complete"] is True
    assert state(settings, cards[0].id) == expected
    session = advance(client, session)
    assert answer(client, session, correct_value)["correct"] is True
    assert state(settings, cards[0].id) == (1, "2026-12-05", "wrong")


def test_straight_back_return_keeps_the_miss(api):
    client, settings = api
    deck, cards = make_deck(settings)
    card_id = cards[0].id
    set_state(settings, card_id, 3, "2027-01-01", "correct")
    session = start(client, deck.id, "all")
    answer(client, session, "3")
    assert answer(client, session, "4")["complete"] is True
    missed = (1, "2026-12-05", "wrong")
    assert state(settings, card_id) == missed

    session = advance(client, session)
    assert session["card"]["id"] == card_id
    assert session["currentIndex"] == 1
    assert answer(client, session, "4")["correct"] is True
    assert state(settings, card_id) == missed
    assert advance(client, session)["complete"] is True
    assert start(client, deck.id, "missed")["totalQuestions"] == 1


def test_missed_new_card_returns_tomorrow_like_a_known_card(api):
    client, settings = api
    deck, _ = make_deck(settings, count=2)
    session = start(client, deck.id)
    missed_id = session["card"]["id"]
    answer(client, session, "3")
    answer(client, session, "4")
    session = advance(client, session)
    answer(client, session, "4")
    session = advance(client, session)

    assert session["card"]["id"] == missed_id
    assert session["currentIndex"] == 2
    assert answer(client, session, "4")["correct"] is True
    assert state(settings, missed_id) == (1, "2026-12-05", "correct")


def test_practice_missed_right_after_a_straight_back_return_does_not_promote(api):
    client, settings = api
    deck, cards = make_deck(settings)
    card_id = cards[0].id
    session = start(client, deck.id)
    answer(client, session, "3")
    answer(client, session, "4")
    session = advance(client, session)
    answer(client, session, "4")
    assert advance(client, session)["complete"] is True
    assert state(settings, card_id) == (1, "2026-12-05", "wrong")

    request = {"deckId": deck.id, "mode": "missed", "fromSessionId": session["id"]}
    practice = client.post("/api/v1/quiz-sessions", json=request)
    assert practice.status_code == 200, practice.text
    assert answer(client, practice.json(), "4")["correct"] is True
    assert state(settings, card_id) == (1, "2026-12-05", "correct")


def test_repeated_solved_answers_and_reveals_do_not_reschedule(api, monkeypatch):
    client, settings = api
    deck, cards = make_deck(settings, card_type="problem")
    session = start(client, deck.id)
    assert answer(client, session)["complete"] is True
    expected = (1, "2026-12-05", "correct")
    assert state(settings, cards[0].id) == expected
    monkeypatch.setattr(study, "today", lambda: date(2026, 12, 5))
    assert answer(client, session)["complete"] is True
    assert answer(client, session, "99")["complete"] is True
    response = client.post(f"/api/v1/quiz-sessions/{session['id']}/cards/{cards[0].id}/reveal-solution")
    assert response.status_code == 200, response.text
    assert state(settings, cards[0].id) == expected
    assert client.get(f"/api/v1/quiz-sessions/{session['id']}").json()["totalQuestions"] == 1
    assert advance(client, session)["complete"] is True
    summary = client.get(f"/api/v1/quiz-sessions/{session['id']}/summary").json()
    assert summary["missedCards"] == []
    assert summary["missedCardIds"] == []
    assert summary["revealedCardIds"] == []


def test_reveal_resets_and_requeues_once_and_summary_retains_unique_prompts(api, monkeypatch):
    client, settings = api
    deck, cards = make_deck(settings, card_type="problem", count=2)
    for card in cards:
        set_state(settings, card.id, 5, "2027-01-01", "correct")
    session = start(client, deck.id)
    first_id = session["card"]["id"]
    first_prompt = session["card"]["question"]
    url = f"/api/v1/quiz-sessions/{session['id']}/cards/{first_id}/reveal-solution"
    response = client.post(url)
    assert response.status_code == 200, response.text
    assert response.json() == {"expectedAnswer": "4", "solutionSteps": ["Add two and two."]}
    expected = (1, "2026-12-05", "wrong")
    assert state(settings, first_id) == expected
    monkeypatch.setattr(study, "today", lambda: date(2026, 12, 5))
    assert client.post(url).status_code == 200
    assert answer(client, session)["complete"] is True
    assert state(settings, first_id) == expected
    waiting = client.get(f"/api/v1/quiz-sessions/{session['id']}").json()
    assert waiting["totalQuestions"] == 3
    assert waiting["requeued"] == 1

    monkeypatch.setattr(study, "today", lambda: TODAY)
    session = advance(client, session)
    second_id = session["card"]["id"]
    second_prompt = session["card"]["question"]
    answer(client, session, "99")
    answer(client, session)
    for expected_id in (first_id, second_id):
        session = advance(client, session)
        assert session["card"]["id"] == expected_id
        assert answer(client, session)["correct"] is True
    assert advance(client, session)["complete"] is True
    summary = client.get(f"/api/v1/quiz-sessions/{session['id']}/summary").json()
    assert summary["totalQuestions"] == 4
    assert summary["firstTryCorrect"] == 0
    assert {item["id"]: item["prompt"] for item in summary["missedCards"]} == {first_id: first_prompt, second_id: second_prompt}
    assert len(summary["missedCards"]) == 2
    assert set(summary["missedCardIds"]) == {first_id, second_id}
    assert len(summary["missedCardIds"]) == 2
    assert summary["revealedCardIds"] == [first_id]


def test_missed_mode_uses_latest_result_not_lifetime_misses(api):
    client, settings = api
    deck, cards = make_deck(settings, count=4)
    set_state(settings, cards[0].id, 1, "2026-12-05", "wrong", misses=0)
    set_state(settings, cards[1].id, 2, "2026-12-07", "correct", misses=12)
    set_state(settings, cards[2].id, 0, None, None, misses=5)
    set_state(settings, cards[3].id, 0, None, None)
    session = start(client, deck.id, "missed")
    assert session["totalQuestions"] == 1
    assert session["card"]["id"] == cards[0].id
    answer(client, session)
    assert advance(client, session)["complete"] is True
    empty = client.post("/api/v1/quiz-sessions", json={"deckId": deck.id, "mode": "missed"})
    assert empty.status_code == 422
    assert empty.json()["error"]["code"] == "empty_session"


def test_practice_missed_includes_a_miss_corrected_on_return(api):
    client, settings = api
    deck, _ = make_deck(settings, count=3)
    session = start(client, deck.id)
    missed_id = session["card"]["id"]
    assert answer(client, session, "3")["correct"] is False
    for _ in range(3):
        assert answer(client, session)["correct"] is True
        session = advance(client, session)
    assert session["card"]["id"] == missed_id
    assert answer(client, session)["correct"] is True
    assert advance(client, session)["complete"] is True

    request = {"deckId": deck.id, "mode": "missed"}
    practice = client.post("/api/v1/quiz-sessions", json={**request, "fromSessionId": session["id"]})
    assert practice.status_code == 200, practice.text
    assert practice.json()["totalQuestions"] == 1
    assert practice.json()["card"]["id"] == missed_id
    assert client.post("/api/v1/quiz-sessions", json=request).status_code == 422


def test_practice_missed_rejects_unknown_and_other_deck_sessions(api):
    client, settings = api
    deck, cards = make_deck(settings)
    set_state(settings, cards[0].id, 1, "2026-12-05", "wrong")
    other, _ = make_deck(settings, name="Other")
    source = start(client, other.id)
    request = {"deckId": deck.id, "mode": "missed"}
    missing = client.post("/api/v1/quiz-sessions", json={**request, "fromSessionId": "unknown"})
    assert missing.status_code == 404
    mismatch = client.post("/api/v1/quiz-sessions", json={**request, "fromSessionId": source["id"]})
    assert mismatch.status_code == 422
    assert mismatch.json()["error"]["code"] == "deck_mismatch"


@pytest.mark.parametrize("clear_in_return_pass", [False, True])
def test_missed_selection_clears_only_after_a_first_try_correct(api, clear_in_return_pass):
    client, settings = api
    deck, _ = make_deck(settings, count=2 if clear_in_return_pass else 1)
    detail_path = f"/api/v1/decks/{deck.id}"
    session = start(client, deck.id)
    missed_id = session["card"]["id"]
    answer(client, session, "3")
    answer(client, session)
    assert client.get(detail_path).json()["totalMisses"] == 1
    assert client.get("/api/v1/decks").json()[0]["totalMisses"] == 1
    missed = start(client, deck.id, "missed")
    assert missed["card"]["id"] == missed_id
    assert missed["totalQuestions"] == 1
    if clear_in_return_pass:
        # Answer the other card first so the return is not straight back.
        session = advance(client, session)
        answer(client, session)
        session = advance(client, session)
        assert session["card"]["id"] == missed_id
    else:
        session = missed
    answer(client, session)
    assert state(settings, missed_id)[2] == "correct"
    assert CardRepository(settings.database_path).get(missed_id).times_missed > 0
    assert client.get(detail_path).json()["totalMisses"] == 0
    assert client.get("/api/v1/decks").json()[0]["totalMisses"] == 0
    empty = client.post("/api/v1/quiz-sessions", json={"deckId": deck.id, "mode": "missed"})
    assert empty.status_code == 422
    assert empty.json()["error"]["code"] == "empty_session"


def test_new_mode_only_includes_box_zero_cards(api):
    client, settings = api
    deck, (studied, new) = make_deck(settings, count=2)
    set_state(settings, studied.id, 1, TODAY.isoformat(), "wrong")

    session = start(client, deck.id, "new")
    assert session["totalQuestions"] == 1
    assert session["card"]["id"] == new.id
    answer(client, session)
    assert advance(client, session)["complete"] is True

    empty = client.post("/api/v1/quiz-sessions", json={"deckId": deck.id, "mode": "new"})
    assert empty.status_code == 422
    assert empty.json()["error"]["code"] == "empty_session"
    assert empty.json()["error"]["message"] == (
        "There are no new cards in this deck. Use Start all to study every card."
    )


def test_due_mode_only_includes_started_cards_due_on_or_before_today(api):
    client, settings = api
    deck, cards = make_deck(settings, count=7)
    schedules = [(1, "2026-12-03"), (5, "2026-12-04"), (2, "2026-12-05"), (3, None), (0, None), (0, "2026-12-03"), (4, "2027-01-01")]
    for card, (box, due) in zip(cards, schedules):
        set_state(settings, card.id, box, due, "correct" if box else None)
    session = start(client, deck.id, "due")
    assert session["totalQuestions"] == 2
    seen = set()
    for _ in range(2):
        seen.add(session["card"]["id"])
        answer(client, session)
        session = advance(client, session)
    assert seen == {cards[0].id, cards[1].id}
    assert session["complete"] is True
    empty = client.post("/api/v1/quiz-sessions", json={"deckId": deck.id, "mode": "due"})
    assert empty.status_code == 422
    assert empty.json()["error"]["code"] == "empty_session"
    assert empty.json()["error"]["message"] == (
        "Nothing is due in this deck today. Use Start all to study every card."
    )


@pytest.mark.parametrize("mode", ["all", "missed"])
def test_empty_non_due_sessions_keep_the_generic_message(api, mode):
    client, settings = api
    deck = DeckRepository(settings.database_path).create("Empty", "", "Math")
    response = client.post("/api/v1/quiz-sessions", json={"deckId": deck.id, "mode": mode})
    assert response.status_code == 422
    assert response.json()["error"]["message"] == "No cards match this quiz mode"


def test_today_is_read_only_and_lists_only_due_decks_in_descending_count(api):
    client, settings = api
    smaller, small_cards = make_deck(settings, name="One due", subject="Science")
    larger, large_cards = make_deck(settings, name="Three due", count=4)
    future, future_cards = make_deck(settings, name="Not yet")
    DeckRepository(settings.database_path).create("Empty", "", "History")
    set_state(settings, small_cards[0].id, 5, "2026-12-04", "correct")
    for card in large_cards[:3]:
        set_state(settings, card.id, 1, "2026-12-01", "wrong")
    set_state(settings, large_cards[3].id, 0, "2026-12-01", None)
    set_state(settings, future_cards[0].id, 3, "2026-12-05", "correct")
    with closing(sqlite3.connect(settings.database_path)) as connection:
        before = list(connection.iterdump())
    expected = {
        "date": "2026-12-04", "dueCount": 4,
        "decks": [
            {"deckId": larger.id, "name": "Three due", "subject": "Math", "due": 3, "sessionSize": 3, "catchUpDays": 1},
            {"deckId": smaller.id, "name": "One due", "subject": "Science", "due": 1, "sessionSize": 1, "catchUpDays": 1},
        ],
    }
    for _ in range(2):
        response = client.get("/api/v1/review/today")
        assert response.status_code == 200, response.text
        assert response.json() == expected
    with closing(sqlite3.connect(settings.database_path)) as connection:
        assert list(connection.iterdump()) == before


def test_today_with_no_due_cards_returns_an_empty_list(api):
    client, settings = api
    make_deck(settings)
    response = client.get("/api/v1/review/today")
    assert response.status_code == 200, response.text
    assert response.json() == {"date": "2026-12-04", "dueCount": 0, "decks": []}


def test_list_and_detail_progress_partition_all_boxes_independently_of_due(api):
    client, settings = api
    deck, cards = make_deck(settings, count=10)
    empty = DeckRepository(settings.database_path).create("Empty", "", "History")
    schedules = [
        (0, None), (0, "2026-12-01"),
        (1, "2026-12-04"), (2, None), (3, "2026-12-05"),
        (4, "2026-12-03"), (5, None), (5, "2026-12-05"),
        (1, None), (4, None),
    ]
    for card, (box, due) in zip(cards, schedules):
        set_state(settings, card.id, box, due, "correct" if box else None)
    response = client.get("/api/v1/decks")
    assert response.status_code == 200, response.text
    listing = {item["id"]: item for item in response.json()}
    for deck_id, expected in [(deck.id, {"new": 2, "learning": 4, "mastered": 4, "due": 2}), (empty.id, {"new": 0, "learning": 0, "mastered": 0, "due": 0})]:
        assert listing[deck_id]["progress"] == expected
        assert sum(expected[key] for key in ("new", "learning", "mastered")) == listing[deck_id]["cardCount"]
        for suffix in ("", "?include=cards"):
            detail = client.get(f"/api/v1/decks/{deck_id}{suffix}")
            assert detail.status_code == 200, detail.text
            assert detail.json()["progress"] == expected
            assert detail.json()["cardCount"] == listing[deck_id]["cardCount"]


def test_schema_initialization_is_idempotent_and_does_not_invent_legacy_history(tmp_path):
    database_path = tmp_path / "legacy.db"
    with closing(sqlite3.connect(database_path)) as connection:
        connection.executescript(
            """
            CREATE TABLE decks (
                id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
                modules_included TEXT NOT NULL, subject TEXT NOT NULL
            );
            CREATE TABLE cards (
                id INTEGER PRIMARY KEY AUTOINCREMENT, deck_id INTEGER, type TEXT NOT NULL,
                question TEXT NOT NULL, correct_answer TEXT NOT NULL, options TEXT,
                times_missed INTEGER DEFAULT 0,
                FOREIGN KEY (deck_id) REFERENCES decks(id) ON DELETE CASCADE
            );
            INSERT INTO decks VALUES (17, 'Legacy deck', 'old.pdf', 'Algebra');
            INSERT INTO cards VALUES (23, 17, 'multiple_choice', 'Original question', '4', '["3", "4"]', 7);
            """
        )
        initialize_schema(connection)
        initialize_schema(connection)
        connection.commit()
        assert connection.execute(
            "SELECT id, name, modules_included, subject, module_ids FROM decks"
        ).fetchall() == [(17, "Legacy deck", "old.pdf", "Algebra", None)]
        assert connection.execute(
            "SELECT id, deck_id, type, question, correct_answer, options, times_missed, srs_box, srs_due, last_result FROM cards"
        ).fetchall() == [(23, 17, "multiple_choice", "Original question", "4", '["3", "4"]', 7, 0, None, None)]
        connection.execute(
            "INSERT INTO cards (deck_id, type, question, correct_answer) VALUES (17, 'problem', 'New question', '9')"
        )
        assert connection.execute(
            "SELECT srs_box, srs_due, last_result FROM cards WHERE question = 'New question'"
        ).fetchone() == (0, None, None)


def test_study_counts_include_unknown_types_and_latest_misses(api):
    _, settings = api
    deck = DeckRepository(settings.database_path).create_with_cards(
        "Mixed", "", "Math",
        [
            NewCard("multiple_choice", "First", "4"),
            NewCard("multiple_choice", "Second", "4"),
            NewCard("custom", "Other", "4"),
        ],
    )
    empty = DeckRepository(settings.database_path).create("Empty", "", "Math")
    repository = CardRepository(settings.database_path)
    cards = repository.list_for_deck(deck.id)
    set_state(settings, cards[0].id, 2, "2026-12-07", "correct", misses=2)
    set_state(settings, cards[2].id, 1, "2026-12-05", "wrong", misses=3)
    counts, _ = repository.study_counts_by_deck(TODAY.isoformat())
    assert counts == {
        deck.id: {"multiple_choice": (2, 0), "custom": (1, 1)},
    }
    assert empty.id not in counts


@pytest.mark.parametrize("action", ["answer", "reveal"])
def test_non_current_and_completed_submissions_are_explicit_errors(api, action):
    client, settings = api
    deck, cards = make_deck(settings, count=2, card_type="problem")
    session = start(client, deck.id)
    other_id = next(card.id for card in cards if card.id != session["card"]["id"])

    def submit(card_id):
        prefix = f"/api/v1/quiz-sessions/{session['id']}"
        if action == "reveal":
            return client.post(f"{prefix}/cards/{card_id}/reveal-solution")
        return client.post(
            f"{prefix}/answers",
            json={"cardId": card_id, "answer": {"type": "problem", "value": "4"}},
        )

    response = submit(other_id)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "not_current_card"
    assert state(settings, other_id) == (0, None, None)
    assert client.get(f"/api/v1/quiz-sessions/{session['id']}/summary").json()["attempted"] == 0
    for _ in cards:
        answer(client, session)
        session = advance(client, session)
    before = [state(settings, card.id) for card in cards]
    response = submit(other_id)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "not_current_card"
    assert [state(settings, card.id) for card in cards] == before


@pytest.mark.parametrize("status,wrong_count,revealed", [("correct", 0, 0), ("correct", 1, 1), ("wrong", 1, 0), ("wrong", 1, 1)])
def test_existing_attempts_resume_without_rewriting_history(tmp_path, monkeypatch, status, wrong_count, revealed):
    monkeypatch.setattr(study, "today", lambda: TODAY)
    database_path = tmp_path / "legacy_sessions.db"
    deck = DeckRepository(database_path).create_with_cards(
        "Legacy", "", "Math", [NewCard("multiple_choice", prompt, "4") for prompt in ("First", "Second")],
    )
    cards = CardRepository(database_path).list_for_deck(deck.id)
    with closing(sqlite3.connect(database_path)) as connection:
        connection.executescript(
            """
            CREATE TABLE quiz_sessions (
                id TEXT PRIMARY KEY, deck_id INTEGER NOT NULL, mode TEXT NOT NULL, card_order TEXT NOT NULL,
                current_index INTEGER NOT NULL DEFAULT 0, completed INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE quiz_attempts (
                session_id TEXT NOT NULL, card_id INTEGER NOT NULL, status TEXT NOT NULL,
                wrong_count INTEGER NOT NULL DEFAULT 0, revealed INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (session_id, card_id)
            );
            """
        )
        connection.execute(
            "INSERT INTO quiz_sessions (id, deck_id, mode, card_order, current_index) VALUES ('legacy', ?, 'all', ?, 1)",
            (deck.id, f"[{cards[0].id}, {cards[1].id}]"),
        )
        original = [
            ("legacy", cards[0].id, "correct", 0, 0),
            ("legacy", cards[1].id, status, wrong_count, revealed),
        ]
        connection.executemany("INSERT INTO quiz_attempts VALUES (?, ?, ?, ?, ?)", original)
        connection.commit()
    ApiRepository(database_path)
    repository = ApiRepository(database_path)
    with closing(sqlite3.connect(database_path)) as connection:
        assert connection.execute("SELECT * FROM quiz_attempts ORDER BY card_id").fetchall() == [
            (*row, None) for row in original
        ]
    service = QuizService(repository, database_path)
    if revealed:
        assert service.grade("legacy", cards[1].id, "multiple_choice", "3").complete is True
        with closing(sqlite3.connect(database_path)) as connection:
            assert connection.execute("SELECT * FROM quiz_attempts ORDER BY card_id").fetchall() == [
                (*row, None) for row in original
            ]
    elif status == "wrong":
        assert service.grade("legacy", cards[1].id, "multiple_choice", "4").complete is True
    assert service.advance("legacy").complete is True
    stored_cards = CardRepository(database_path).list_for_deck(deck.id)
    assert [(card.srs_box, card.srs_due, card.last_result) for card in stored_cards] == [
        (0, None, None), (0, None, None),
    ]


def test_parallel_submissions_schedule_and_requeue_once_per_pass(api):
    client, settings = api
    deck, cards = make_deck(settings)
    card_id = cards[0].id
    session = start(client, deck.id)
    repository = ApiRepository(settings.database_path)
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda _: repository.record_attempt(session["id"], card_id, False), range(6)))
    assert results.count(True) == 1
    waiting = client.get(f"/api/v1/quiz-sessions/{session['id']}").json()
    assert waiting["totalQuestions"] == 2
    assert waiting["requeued"] == 1
    assert state(settings, card_id) == (1, "2026-12-05", "wrong")
    answer(client, session)
    session = advance(client, session)
    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(lambda _: repository.record_attempt(session["id"], card_id, True), range(6)))
    assert state(settings, card_id) == (1, "2026-12-05", "wrong")
    assert CardRepository(settings.database_path).get(card_id).times_missed == 1
    assert advance(client, session)["complete"] is True


def test_enumeration_needs_only_the_number_the_question_asks_for(api):
    client, settings = api
    items = ["owner (user)", "group", "others"]
    deck = DeckRepository(settings.database_path).create_with_cards(
        "Linux", "module.pdf", "DevNet",
        [NewCard("enumeration", "Name two Linux file permission categories.", json.dumps(items), items)],
    )
    session = start(client, deck.id)
    assert session["card"]["expectedCount"] == 2
    graded = answer(client, session, "owner, group")
    assert graded["correct"] is True
    assert graded["caughtItems"] == ["owner (user)", "group"]
    assert graded["missedItems"] == []


@pytest.mark.parametrize(
    ("question", "key", "value", "correct"),
    [
        ("Stop every nginx process.", "kill $(pidof nginx)", "pkill nginx", True),
        ("Fill in the blank: svc = SVC(____=1000)", "C", "c", False),
        ("Fill in the blank: svc = SVC(____=1000)", "C", "C", True),
    ],
)
def test_problem_card_uses_accepted_answers_and_code_case(api, question, key, value, correct):
    client, settings = api
    options = {"final_answer": key, "solution_steps": [], "accepted_answers": ["pkill nginx"]}
    deck = DeckRepository(settings.database_path).create_with_cards(
        "Commands", "module.pdf", "DevNet", [NewCard("problem", question, key, options)],
    )
    assert answer(client, start(client, deck.id), value)["correct"] is correct


@pytest.mark.parametrize(
    ("value", "feedback", "missed"),
    [
        ("train, test, loss", "One answer does not belong: loss.", []),
        ("train, test, loss, epoch", "2 answers do not belong: loss, epoch.", []),
        ("test, train", "Right items, but not in the order asked.", []),
        ("train", "Not correct yet; try again or reveal the worked solution.", ["Test", "Deploy"]),
    ],
)
def test_enumeration_feedback_names_an_extra_entry_or_the_wrong_order(api, value, feedback, missed):
    client, settings = api
    items = ["Train", "Test", "Deploy"]
    deck = DeckRepository(settings.database_path).create_with_cards(
        "Steps", "module.pdf", "ML",
        [NewCard("enumeration", "Name two steps in order.", json.dumps(items), items)],
    )
    graded = answer(client, start(client, deck.id), value)
    assert graded["correct"] is False
    assert graded["feedback"] == feedback
    assert graded["missedItems"] == missed


def make_due_deck(settings, due_count, name="Behind"):
    deck, cards = make_deck(settings, name=name, count=due_count)
    for index, card in enumerate(cards):
        due = (TODAY - timedelta(days=index + 1)).isoformat()
        set_state(settings, card.id, 1, due, "correct")
    return deck, cards


@pytest.mark.parametrize("due_count, expected_size", [(30, 30), (31, 30), (212, 30)])
def test_due_session_takes_at_most_the_daily_limit(api, due_count, expected_size):
    client, settings = api
    deck, _ = make_due_deck(settings, due_count)
    assert start(client, deck.id, "due")["totalQuestions"] == expected_size


def test_over_limit_due_session_takes_oldest_first_then_wrong_last_time(api):
    client, settings = api
    deck, cards = make_deck(settings, count=33)
    # Cards 0-29 are due on distinct days (card 0 the oldest); 30 and 31 are due
    # on the same later day, 31 was answered wrong; 32 is the newest.
    for index, card in enumerate(cards[:30]):
        set_state(settings, card.id, 1, (TODAY - timedelta(days=40 - index)).isoformat(), "correct")
    same_day = (TODAY - timedelta(days=5)).isoformat()
    set_state(settings, cards[30].id, 1, same_day, "correct")
    set_state(settings, cards[31].id, 1, same_day, "wrong")
    set_state(settings, cards[32].id, 1, TODAY.isoformat(), "correct")

    def chosen_order():
        session = start(client, deck.id, "due")
        return json.loads(ApiRepository(settings.database_path).get_session(session["id"])["card_order"])

    assert chosen_order() == [card.id for card in cards[:30]]

    # Without the 30 oldest, the wrong card comes before the correct card of the same day.
    for card in cards[:28]:
        set_state(settings, card.id, 1, TODAY.isoformat(), "correct")
    assert chosen_order()[:4] == [cards[28].id, cards[29].id, cards[31].id, cards[30].id]


def test_new_cards_wait_until_the_due_pile_is_at_the_limit(api):
    client, settings = api
    deck, cards = make_due_deck(settings, 31)
    new_card = CardRepository(settings.database_path).add(deck.id, NewCard("multiple_choice", "Fresh", "4", ["3", "4"]))
    blocked = client.post("/api/v1/quiz-sessions", json={"deckId": deck.id, "mode": "new"})
    assert blocked.status_code == 422
    assert blocked.json()["error"]["code"] == "too_many_due"

    set_state(settings, cards[0].id, 2, (TODAY + timedelta(days=3)).isoformat(), "correct")
    session = start(client, deck.id, "new")
    assert session["card"]["id"] == new_card.id


def test_other_decks_are_not_trimmed_by_a_big_pile(api):
    client, settings = api
    make_due_deck(settings, 40, name="Behind")
    small, _ = make_due_deck(settings, 5, name="Small")
    fresh, _ = make_deck(settings, name="Fresh", count=2)
    assert start(client, small.id, "due")["totalQuestions"] == 5
    assert start(client, fresh.id, "new")["totalQuestions"] == 2


def test_today_reports_session_size_and_days_to_catch_up(api):
    client, settings = api
    behind, _ = make_due_deck(settings, 212, name="Behind")
    on_track, _ = make_due_deck(settings, 30, name="On track")
    decks = {item["deckId"]: item for item in client.get("/api/v1/review/today").json()["decks"]}
    assert (decks[behind.id]["due"], decks[behind.id]["sessionSize"], decks[behind.id]["catchUpDays"]) == (212, 30, 8)
    assert (decks[on_track.id]["due"], decks[on_track.id]["sessionSize"], decks[on_track.id]["catchUpDays"]) == (30, 30, 1)
