"""Offline regressions for safe symbolic grading and quiz answer validation."""

from __future__ import annotations

import builtins
from time import perf_counter
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from andyhub_api.main import create_app
from andyhub_api.settings import Settings
from grading import _symbolic_equivalent, grade_problem_answer
from repositories import DeckRepository, NewCard


@pytest.fixture
def client(tmp_path):
    settings = Settings(
        database_path=tmp_path / "reviewer.db",
        uploads_directory=tmp_path / "uploads",
        extraction_cache_directory=tmp_path / "cache",
        initialize_course_memory=False,
        start_generation_worker=False,
    )
    app = create_app(
        settings,
        dependencies_factory=Mock(side_effect=AssertionError("Quiz tests must not start generation")),
    )
    with TestClient(app) as client:
        yield client


def _start_quiz(client, card):
    deck = DeckRepository(client.app.state.settings.database_path).create_with_cards(
        "Security checks", "module.pdf", "Math", [card]
    )
    response = client.post("/api/v1/quiz-sessions", json={"deckId": deck.id, "mode": "all"})
    assert response.status_code == 200, response.text
    session = response.json()
    return f"/api/v1/quiz-sessions/{session['id']}/answers", session["card"]["id"]


@pytest.fixture
def import_sentinel(monkeypatch):
    original_import = builtins.__import__
    sentinel = Mock()

    def tracked_import(name, globals=None, locals=None, fromlist=(), level=0):
        # An explicit __import__('os') call omits the globals passed by an import statement.
        if name == "os" and globals is None:
            sentinel()
        return original_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", tracked_import)
    return sentinel


@pytest.mark.parametrize(
    "answer",
    [
        "__import__('os').getpid()",
        "eval(chr(49))",
        "getattr(x, chr(95))",
        "().__class__",
        "(lambda: 1)()",
        "9**99**99",
    ],
)
def test_quiz_rejects_unsafe_problem_answers(client, import_sentinel, answer):
    url, card_id = _start_quiz(client, NewCard("problem", "Solve", "x+1"))
    started = perf_counter()
    response = client.post(url, json={"cardId": card_id, "answer": {"type": "problem", "value": answer}})
    assert perf_counter() - started < 2
    assert response.status_code == 200, response.text
    assert response.json()["correct"] is False
    import_sentinel.assert_not_called()


def test_grading_rejects_unsafe_stored_answer(import_sentinel):
    result = grade_problem_answer("x+1", "__import__('os').getpid()")
    assert result.tier == "fail"
    import_sentinel.assert_not_called()


@pytest.mark.parametrize(
    ("answer", "expected", "tier"),
    [
        ("2x+3", "3+2*x", "symbolic"),
        ("sqrt(2)/2", "1/sqrt(2)", "numeric"),
        ("sin(x)**2+cos(x)**2", "1", "symbolic"),
        ("x^99", "x**98*x", "symbolic"),
        ("x**n*x", "x ^ n * x", "symbolic"),
    ],
)
def test_safe_math_still_matches(answer, expected, tier):
    assert _symbolic_equivalent(answer, expected)
    assert grade_problem_answer(answer, expected).tier == tier


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("+".join(["x"] * 101), "101*x"),
        ("2.e2*x", "200*x"),
        ("x**100", "x**50*x**50"),
        ("x**2.0", "x**2"),
        ("x**(2)", "x*x"),
        ("x ^ 2 ** 2", "x**4"),
    ],
)
def test_disallowed_symbolic_forms_do_not_match(answer, expected):
    assert not _symbolic_equivalent(answer, expected)
    assert not _symbolic_equivalent(expected, answer)


@pytest.mark.parametrize(
    "card",
    [
        NewCard("multiple_choice", "Choose", "A", ["A", "B"]),
        NewCard("enumeration", "List", "closure", ["closure"]),
        NewCard("problem", "Solve", "x+1"),
    ],
    ids=["multiple_choice", "enumeration", "problem"],
)
def test_quiz_answer_length_limit(client, card):
    url, card_id = _start_quiz(client, card)
    answer = {"type": card.card_type, "value": "a" * 2000}
    response = client.post(url, json={"cardId": card_id, "answer": answer})
    assert response.status_code == 200, response.text

    answer["value"] += "a"
    response = client.post(url, json={"cardId": card_id, "answer": answer})
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "validation_error"
