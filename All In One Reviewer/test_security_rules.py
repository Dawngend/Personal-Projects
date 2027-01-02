"""Offline regressions for AndyHub security rules."""

from __future__ import annotations

import builtins
from contextlib import nullcontext
from io import BytesIO
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import Mock
from zipfile import ZipFile, ZipInfo

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pptx import Presentation

from andyhub_api.main import create_app
from andyhub_api.persistence import ApiRepository
from andyhub_api.settings import Settings
from extractor import extract_text_from_pdf, extract_text_from_pptx, process_module_file_v2
from grading import _symbolic_equivalent, grade_problem_answer
from repositories import DeckRepository, NewCard, open_connection


PDF = "application/pdf"
PPTX = "application/vnd.openxmlformats-officedocument.presentationml.presentation"


@pytest.fixture
def max_upload_bytes():
    return Settings.max_upload_bytes


@pytest.fixture
def client_factory(tmp_path):
    def make_client(*, chat_clock=perf_counter, **settings_overrides):
        settings = Settings(
            database_path=tmp_path / "reviewer.db",
            uploads_directory=tmp_path / "uploads",
            extraction_cache_directory=tmp_path / "cache",
            initialize_course_memory=False,
            start_generation_worker=False,
            **settings_overrides,
        )
        app = create_app(
            settings,
            dependencies_factory=Mock(side_effect=AssertionError("Security tests must not start generation")),
            chat_clock=chat_clock,
        )
        return TestClient(app)

    return make_client


@pytest.fixture
def client(client_factory, max_upload_bytes):
    with client_factory(max_upload_bytes=max_upload_bytes) as client:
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
    ("answer", "expected"),
    [
        ("+".join(f"sin({i}*x)^2+cos({i}*x)^2" for i in range(1, 8)), "7"),
        ("(x, (x+y)^99)", "(x, (y+x)^99)"),
    ],
)
def test_quiz_rejects_heavy_symbolic_answers_promptly(client, answer, expected):
    url, card_id = _start_quiz(client, NewCard("problem", "Solve", expected))
    started = perf_counter()
    response = client.post(url, json={"cardId": card_id, "answer": {"type": "problem", "value": answer}})
    assert perf_counter() - started < 3
    assert response.status_code == 200, response.text
    assert response.json()["correct"] is False


def test_quiz_rejects_nested_symbolic_tuple(client):
    url, card_id = _start_quiz(client, NewCard("problem", "Solve", "((x, y), z+0)"))
    answer = {"type": "problem", "value": "((x, y), z)"}
    response = client.post(url, json={"cardId": card_id, "answer": answer})
    assert response.status_code == 200, response.text
    assert response.json()["correct"] is False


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


def _upload(client, name, content, media_type):
    return client.post("/api/v1/modules", files={"files": (name, content, media_type)})


@pytest.mark.parametrize(
    ("name", "content", "media_type", "code"),
    [
        ("notes.pdf", b"<html>Not a PDF</html>", PDF, "unsupported_file"),
        ("notes.exe", b"not a document", "application/octet-stream", "unsupported_file"),
        ("notes.pdf", b"%PDF-1.4\nnotes", "text/html", "unsupported_media_type"),
        ("notes.pptx", b"not a ZIP", PPTX, "unsupported_file"),
        ("notes.pdf", b" " * 1024 + b"%PDF-1.4\nnotes", PDF, "unsupported_file"),
    ],
)
def test_rejected_upload_leaves_no_files(client, name, content, media_type, code):
    response = _upload(client, name, content, media_type)
    assert response.status_code == 415, response.text
    assert response.json()["error"]["code"] == code
    assert not list(client.app.state.settings.uploads_directory.iterdir())


@pytest.mark.parametrize("max_upload_bytes", [1024])
def test_upload_size_limit_leaves_no_files(client):
    response = _upload(client, "notes.pdf", b"%PDF-" + b"x" * 1020, PDF)
    assert response.status_code == 413, response.text
    assert response.json()["error"]["code"] == "upload_too_large"
    assert not list(client.app.state.settings.uploads_directory.iterdir())


@pytest.mark.parametrize("prefix_length", [0, 1019])
def test_upload_accepts_pdf_header_in_first_1024_bytes(client, prefix_length):
    content = b" " * prefix_length + b"%PDF-1.4\nnotes"
    response = _upload(client, "notes.pdf", content, PDF)
    assert response.status_code == 201, response.text
    stored_file, = client.app.state.settings.uploads_directory.iterdir()
    assert stored_file.read_bytes() == content


@pytest.mark.parametrize("entry_name", ["[Content_Types].xml", "ppt/presentation.xml"])
def test_upload_rejects_zip_missing_pptx_entry(client, entry_name):
    content = BytesIO()
    with ZipFile(content, "w") as archive:
        archive.writestr(entry_name, b"")

    response = _upload(client, "notes.pptx", content.getvalue(), PPTX)
    assert response.status_code == 415, response.text
    assert response.json()["error"]["code"] == "unsupported_file"
    assert not list(client.app.state.settings.uploads_directory.iterdir())


@pytest.mark.parametrize(("entry_count", "status_code"), [(2, 201), (10_000, 201), (10_001, 415)])
def test_upload_limits_pptx_entry_count(client, entry_count, status_code):
    content = BytesIO()
    with ZipFile(content, "w") as archive:
        archive.writestr("[Content_Types].xml", b"")
        for index in range(entry_count - 1):
            archive.writestr(f"ppt/{index}.xml", b"")

    response = _upload(client, "notes.pptx", content.getvalue(), PPTX)
    assert response.status_code == status_code, response.text
    if status_code == 415:
        assert response.json()["error"]["code"] == "unsupported_file"
        assert not list(client.app.state.settings.uploads_directory.iterdir())


def test_upload_limits_total_uncompressed_pptx_size(client):
    content = BytesIO()
    with ZipFile(content, "w") as archive:
        for name in ("[Content_Types].xml", "ppt/presentation.xml"):
            entry = ZipInfo(name)
            archive.writestr(entry, b"")
            # Set the size in the central directory without writing a large payload.
            entry.file_size = 100 * 1024 * 1024 + 1

    response = _upload(client, "notes.pptx", content.getvalue(), PPTX)
    assert response.status_code == 415, response.text
    assert response.json()["error"]["code"] == "unsupported_file"
    assert not list(client.app.state.settings.uploads_directory.iterdir())


@pytest.mark.parametrize("scanned_pages", [150, 152])
def test_pdf_ocr_limit_keeps_later_text(tmp_path, monkeypatch, scanned_pages):
    scan = Mock()
    scan.extract_text.return_value = ""
    first = Mock()
    first.extract_text.return_value = "Introduction " * 5
    last = Mock()
    last.extract_text.return_value = "Conclusion " * 5
    pages = [first] * (499 - scanned_pages) + [scan] * scanned_pages + [last]
    monkeypatch.setattr("extractor.pdfplumber.open", Mock(return_value=nullcontext(SimpleNamespace(pages=pages))))
    ocr = Mock(return_value="Scanned text")
    monkeypatch.setattr("extractor.pytesseract.image_to_string", ocr)
    cache = tmp_path / "cache.txt"

    text = extract_text_from_pdf("notes.pdf", cache)

    assert scan.to_image.call_count == ocr.call_count == 150
    assert text.count("Scanned text") == 150
    assert text.count("OCR stopped after 150 pages") == (1 if scanned_pages > 150 else 0)
    assert "Conclusion" in text
    assert cache.read_text(encoding="utf-8") == text


def test_extract_pptx_skips_tiff_and_keeps_slide_text(tmp_path, monkeypatch):
    ocr = Mock()
    monkeypatch.setattr("extractor.pytesseract.image_to_string", ocr)
    picture = BytesIO()
    Image.new("RGB", (2, 2)).save(picture, format="TIFF")
    picture.seek(0)
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[5])
    slide.shapes.title.text = "Text beside a TIFF"
    slide.shapes.add_picture(picture, 0, 0)
    source = tmp_path / "notes.pptx"
    presentation.save(source)

    text = extract_text_from_pptx(source, tmp_path / "cache.txt")

    assert "Text beside a TIFF" in text
    ocr.assert_not_called()


@pytest.fixture
def module_id(client):
    return _upload_pdf_module(client)


def _upload_pdf_module(client, filename="notes.pdf"):
    response = _upload(client, filename, f"%PDF-1.4\n{filename}".encode(), PDF)
    assert response.status_code == 201
    return response.json()["items"][0]["id"]


JOB_REQUESTS = [
    ("/api/v1/generation-jobs", {"deckName": "Review", "subject": "Math", "totalQuestions": 1}),
    ("/api/v1/note-jobs", {"title": "Review", "subject": "Math"}),
]


@pytest.mark.parametrize(("url", "fields"), JOB_REQUESTS)
def test_job_reports_pdf_page_limit(client, module_id, monkeypatch, url, fields):
    page = Mock()
    pdf = SimpleNamespace(pages=[page] * 501)
    monkeypatch.setattr("extractor.pdfplumber.open", Mock(return_value=nullcontext(pdf)))
    state = client.app.state
    monkeypatch.setattr("extractor.EXTRACTION_CACHE_DIR", state.settings.extraction_cache_directory)
    service = state.generation_service if "deckName" in fields else state.note_service
    service.dependencies_factory = Mock(return_value=Mock(extract_file=process_module_file_v2))

    queued = client.post(url, json={**fields, "moduleIds": [module_id]}).json()
    assert service.run_pending_once()
    job = client.get(f"{url}/{queued['id']}").json()

    assert job["status"] == "failed"
    assert job["error"] == "This PDF has more than 500 pages. Split it into smaller files."
    page.extract_text.assert_not_called()
    assert not list(state.settings.extraction_cache_directory.glob("*.txt"))


@pytest.mark.parametrize("terminal_status", ["complete", "failed"])
def test_generation_and_note_queues_have_independent_caps(client_factory, terminal_status):
    with client_factory(max_active_jobs=2) as client:
        module_id = _upload_pdf_module(client)
        database_path = client.app.state.settings.database_path
        repository = ApiRepository(database_path)
        queues = [
            ("generation_jobs", {"totalQuestions": 2}, repository.update_job),
            ("note_jobs", {"depth": "deep"}, repository.update_note_job),
        ]
        pending = []
        for (url, fields), (table, variation, update) in zip(JOB_REQUESTS, queues):
            payload = {**fields, "moduleIds": [module_id]}
            first = client.post(url, json=payload)
            assert first.status_code == 202
            job_id = first.json()["id"]
            repeat = client.post(url, json=payload)
            assert repeat.status_code == 202
            assert repeat.json()["id"] == job_id
            with open_connection(database_path) as connection:
                assert connection.execute(f"SELECT id FROM {table}").fetchall() == [(job_id,)]

            different = client.post(url, json={**payload, **variation})
            assert different.status_code == 202
            assert different.json()["id"] != job_id
            response = client.post(url, json={**payload, "subject": "Physics"})
            assert response.status_code == 429
            assert response.json()["error"]["code"] == "queue_full"
            pending.append((url, payload, update, job_id))

        for url, payload, update, job_id in pending:
            update(job_id, status="running")
            repeat = client.post(url, json=payload)
            assert repeat.status_code == 202
            assert repeat.json()["id"] == job_id
            assert repeat.json()["status"] == "running"

            update(job_id, status=terminal_status)
            restarted = client.post(url, json=payload)
            assert restarted.status_code == 202
            assert restarted.json()["id"] != job_id


def test_tutor_rate_limit_is_shared_and_slides(client_factory, monkeypatch):
    clock = Mock(return_value=0.0)
    chunk = SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="Tutor reply"))])
    complete = Mock(return_value=[chunk])
    groq_client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=complete)))
    get_client = Mock(return_value=groq_client)
    monkeypatch.setattr("andyhub_api.services._get_client", get_client)
    monkeypatch.setattr("andyhub_api.services.process_module_file_v2", lambda _: "Module text")

    with client_factory(chat_requests_per_minute=2, chat_clock=clock) as client:
        first = _upload_pdf_module(client)
        second = _upload_pdf_module(client, "other.pdf")

        def reply(module_id):
            return client.post(f"/api/v1/modules/{module_id}/chat/events", json={"message": "Explain this"})

        assert reply(first).status_code == 200
        clock.return_value = 30.0
        assert reply(second).status_code == 200
        clock.return_value = 59.0
        response = reply(second)
        assert response.status_code == 429
        assert response.json()["error"]["code"] == "rate_limited"
        assert get_client.call_count == complete.call_count == 2

        clock.return_value = 61.0
        response = reply(second)
        assert response.status_code == 200
        assert "Tutor reply" in response.text
        assert reply(first).status_code == 429
        assert get_client.call_count == complete.call_count == 3


@pytest.mark.parametrize(("environment", "status_code"), [("production", 404), ("development", 200)])
def test_api_docs_visibility(client_factory, environment, status_code):
    with client_factory(environment=environment) as client:
        for url in ("/docs", "/redoc", "/openapi.json"):
            assert client.get(url).status_code == status_code


@pytest.mark.parametrize(("url", "fields"), JOB_REQUESTS)
def test_job_request_limits_module_count(client, module_id, url, fields):
    assert client.post(url, json={**fields, "moduleIds": [module_id] * 20}).status_code == 202
    response = client.post(url, json={**fields, "moduleIds": [module_id] * 21})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def _create_test_note(client) -> int:
    return ApiRepository(client.app.state.settings.database_path).create_note(
        "Protected notes",
        "Math",
        [],
        {
            "sections": [
                {
                    "heading": "Linearity",
                    "summary": "Keep this note.",
                    "key_terms": [],
                    "properties": [],
                    "worked_examples": [],
                    "common_mistakes": [],
                    "source_refs": [],
                }
            ],
            "formula_sheet": [],
            "self_check": [],
            "cram_sheet": [],
        },
    )


def test_delete_note_requires_matching_owner_key(client_factory):
    with client_factory(owner_key="owner-secret") as client:
        note_id = _create_test_note(client)

        for headers in (
            None,
            {"X-AndyHub-Owner-Key": ""},
            {"X-AndyHub-Owner-Key": "wrong-secret"},
            {"X-AndyHub-Owner-Key": "owner-secre"},
        ):
            response = client.delete(f"/api/v1/notes/{note_id}", headers=headers)
            assert response.status_code == 403
            body = response.json()
            assert body["error"]["code"] == "forbidden"
            assert body["error"]["message"]
            assert client.get(f"/api/v1/notes/{note_id}").status_code == 200

        deleted = client.delete(
            f"/api/v1/notes/{note_id}",
            headers={"X-AndyHub-Owner-Key": "owner-secret"},
        )
        assert deleted.status_code == 204
        assert client.get(f"/api/v1/notes/{note_id}").status_code == 404


def test_delete_note_refuses_all_requests_when_owner_key_is_empty(client_factory):
    with client_factory(owner_key="") as client:
        note_id = _create_test_note(client)

        for headers in (None, {"X-AndyHub-Owner-Key": ""}, {"X-AndyHub-Owner-Key": "anything"}):
            response = client.delete(f"/api/v1/notes/{note_id}", headers=headers)
            assert response.status_code == 403
            assert response.json()["error"]["code"] == "forbidden"
            assert client.get(f"/api/v1/notes/{note_id}").status_code == 200


def test_settings_defaults_reads_owner_key(monkeypatch):
    monkeypatch.delenv("ANDYHUB_OWNER_KEY", raising=False)
    assert Settings.defaults().owner_key == ""

    monkeypatch.setenv("ANDYHUB_OWNER_KEY", "  owner-secret  ")
    assert Settings.defaults().owner_key == "owner-secret"

    monkeypatch.setenv("ANDYHUB_OWNER_KEY", "   ")
    assert Settings.defaults().owner_key == ""


def test_settings_defaults_reads_class_code(monkeypatch):
    monkeypatch.delenv("ANDYHUB_CLASS_CODE", raising=False)
    assert Settings.defaults().class_code == ""

    monkeypatch.setenv("ANDYHUB_CLASS_CODE", "  math 2027  ")
    assert Settings.defaults().class_code == "math 2027"

    monkeypatch.setenv("ANDYHUB_CLASS_CODE", "   ")
    assert Settings.defaults().class_code == ""


def test_module_file_opens_without_cookie_when_class_code_is_empty(client_factory):
    with client_factory(class_code="") as client:
        module_id = _upload_pdf_module(client)

        file_response = client.get(f"/api/v1/modules/{module_id}/file")
        assert file_response.status_code == 200
        assert file_response.content == b"%PDF-1.4\nnotes.pdf"

        code_response = client.post("/api/v1/class-code", json={"code": "anything"})
        assert code_response.status_code == 204
        assert "set-cookie" not in code_response.headers


def test_module_file_requires_class_code_cookie(client_factory):
    with client_factory(class_code="math 2027") as client:
        module_id = _upload_pdf_module(client)

        # Other endpoints remain unlocked.
        assert client.get("/api/v1/modules").status_code == 200
        assert client.get(f"/api/v1/modules/{module_id}/chat").status_code == 200

        locked = client.get(f"/api/v1/modules/{module_id}/file")
        assert locked.status_code == 401
        assert locked.json()["error"]["code"] == "class_code_required"

        wrong = client.post("/api/v1/class-code", json={"code": "wrong 2027"})
        assert wrong.status_code == 403
        assert wrong.json()["error"]["code"] == "wrong_class_code"
        assert "set-cookie" not in wrong.headers
        assert client.get(f"/api/v1/modules/{module_id}/file").status_code == 401

        unlocked = client.post("/api/v1/class-code", json={"code": " MATH 2027 "})
        assert unlocked.status_code == 204
        assert "andyhub_class" in unlocked.cookies

        opened = client.get(f"/api/v1/modules/{module_id}/file")
        assert opened.status_code == 200
        assert opened.content == b"%PDF-1.4\nnotes.pdf"


def test_old_class_code_cookie_fails_after_code_changes(client_factory):
    with client_factory(class_code="math 2027") as first_client:
        module_id = _upload_pdf_module(first_client)
        unlocked = first_client.post("/api/v1/class-code", json={"code": "math 2027"})
        assert unlocked.status_code == 204
        old_cookie = unlocked.cookies["andyhub_class"]

    with client_factory(class_code="physics 2027") as rotated_client:
        rotated_client.cookies.set("andyhub_class", old_cookie)
        response = rotated_client.get(f"/api/v1/modules/{module_id}/file")
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "class_code_required"


@pytest.mark.parametrize(("environment", "expect_secure"), [("development", False), ("production", True)])
def test_class_code_cookie_attributes_and_opaque_value(client_factory, environment, expect_secure):
    with client_factory(environment=environment, class_code="math 2027") as client:
        response = client.post("/api/v1/class-code", json={"code": "math 2027"})
        assert response.status_code == 204

        cookie_value = response.cookies["andyhub_class"]
        assert len(cookie_value) == 64
        assert "math" not in cookie_value.casefold()
        assert "2027" not in cookie_value

        set_cookie = response.headers["set-cookie"]
        attributes = [part.strip() for part in set_cookie.split(";")[1:]]
        lowered = [part.casefold() for part in attributes]
        assert "httponly" in lowered
        assert "samesite=lax" in lowered
        assert "path=/api/v1/modules" in lowered
        assert f"max-age={180 * 24 * 60 * 60}" in lowered
        assert ("secure" in lowered) is expect_secure
