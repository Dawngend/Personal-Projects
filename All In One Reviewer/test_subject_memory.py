"""Earlier files are used only when the student asks, and course memory stays tidy."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import chromadb
from fastapi.testclient import TestClient

from andyhub_api.main import create_app
from andyhub_api.persistence import ApiRepository
from andyhub_api.schemas import GenerationRequest, NoteRequest
from andyhub_api.settings import Settings
from generator import GenerationDependencies, prepare_custom_deck
from rag_engine import EMBED_BATCH_SIZE, CourseMemory, _reusing_default_embedding
from repositories import DeckRepository

PROJECT_ROOT = Path(__file__).resolve().parent

# Three paragraphs of 9,000 characters each make three chunks of at most 12,000.
MODULE_TEXT = "\n\n".join(letter * 9_000 for letter in "abc")
RAW_CARDS = [{"type": "problem", "question": "Q", "correct_answer": "24", "solution_steps": ["Multiply."]}]
NOTE_PAYLOAD = {
    "sections": [{
        "heading": "H", "summary": "S", "key_terms": [], "properties": [], "worked_examples": [],
        "common_mistakes": [], "source_refs": [],
    }],
    "formula_sheet": [],
    "self_check": [],
}
MEMORY = "<<earlier files>>"


class FakeEmbedding(chromadb.EmbeddingFunction):
    """Stands in for the text model; remembers how many texts each call got."""

    def __init__(self) -> None:
        self.batch_sizes: list[int] = []

    def __call__(self, input):  # noqa: A002 - chroma's own parameter name
        self.batch_sizes.append(len(input))
        return [[float(len(text) % 7), 1.0] for text in input]

    @staticmethod
    def name() -> str:
        return "fake-embedding"

    def get_config(self) -> dict:
        return {}

    @staticmethod
    def build_from_config(config: dict) -> "FakeEmbedding":
        return FakeEmbedding()


class GenerationJobTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        root = Path(self.temporary_directory.name)
        self.settings = Settings(
            database_path=root / "reviewer.db",
            uploads_directory=root / "uploads",
            extraction_cache_directory=root / "cache",
            initialize_course_memory=False,
            start_generation_worker=False,
        )
        self.context_calls: list[tuple[str, str]] = []
        self.sent_texts: list[str] = []
        self.saved_memory: list[tuple[str, str, list[str]]] = []
        self.cards = RAW_CARDS
        self.memory_error: BaseException | None = None

        def get_context(chunk: str, subject: str) -> str:
            self.context_calls.append((chunk, subject))
            return MEMORY

        def query_cards(client, text, prompt):
            self.sent_texts.append(text)
            return self.cards

        def query_notes(client, text, prompt):
            self.sent_texts.append(text)
            return NOTE_PAYLOAD

        def add_memory(name, subject, chunks):
            if self.memory_error:
                raise self.memory_error
            self.saved_memory.append((name, subject, chunks))

        def dependencies() -> GenerationDependencies:
            return GenerationDependencies(
                extract_file=lambda _: MODULE_TEXT,
                create_client=lambda: object(),
                get_context=get_context,
                query_cards=query_cards,
                add_memory=add_memory,
                persist_deck=lambda name, modules, subject, cards: DeckRepository(
                    self.settings.database_path
                ).create_with_cards(name, modules, subject, cards).id,
                sleep=lambda _: None,
                query_notes=query_notes,
            )

        self.app = create_app(self.settings, dependencies_factory=dependencies)
        self.client_context = TestClient(self.app)
        self.client = self.client_context.__enter__()
        upload = self.client.post(
            "/api/v1/modules",
            files=[("files", ("Algebra.pdf", b"%PDF-1.4\nmodule source", "application/pdf"))],
        )
        self.module_id = upload.json()["items"][0]["id"]
        self.chunks = list(
            prepare_custom_deck(
                ["stored"], display_names=["Algebra.pdf"], extract_file=lambda _: MODULE_TEXT,
                report=lambda _: None,
            ).chunks
        )

    def tearDown(self) -> None:
        self.client_context.__exit__(None, None, None)
        self.temporary_directory.cleanup()

    def run_deck(self, **extra) -> dict:
        body = {
            "deckName": "Finals", "subject": "Math", "moduleIds": [self.module_id],
            "questionStyle": "mixed", "totalQuestions": 3, **extra,
        }
        job_id = self.client.post("/api/v1/generation-jobs", json=body).json()["id"]
        self.app.state.generation_service.run_pending_once()
        return self.client.get(f"/api/v1/generation-jobs/{job_id}").json()

    def run_note(self, **extra) -> dict:
        body = {"title": "Finals", "subject": "Math", "moduleIds": [self.module_id], **extra}
        job_id = self.client.post("/api/v1/note-jobs", json=body).json()["id"]
        self.app.state.note_service.run_pending_once()
        return self.client.get(f"/api/v1/note-jobs/{job_id}").json()

    def test_test_module_makes_three_chunks(self) -> None:
        self.assertEqual(len(self.chunks), 3)

    def test_deck_by_default_never_asks_for_memory(self) -> None:
        job = self.run_deck()
        self.assertEqual(job["status"], "complete", job)
        self.assertEqual(self.context_calls, [])
        self.assertEqual(self.sent_texts, self.chunks)

    def test_deck_with_the_choice_on_asks_once_per_chunk(self) -> None:
        job = self.run_deck(includeSubjectMemory=True)
        self.assertEqual(job["status"], "complete", job)
        self.assertEqual(self.context_calls, [(chunk, "Math") for chunk in self.chunks])
        self.assertEqual(self.sent_texts, [chunk + MEMORY for chunk in self.chunks])

    def test_note_by_default_never_asks_for_memory(self) -> None:
        job = self.run_note()
        self.assertEqual(job["status"], "complete", job)
        self.assertEqual(self.context_calls, [])
        self.assertEqual(self.sent_texts, self.chunks)

    def test_note_with_the_choice_on_asks_once_per_chunk(self) -> None:
        job = self.run_note(includeSubjectMemory=True)
        self.assertEqual(job["status"], "complete", job)
        self.assertEqual(self.context_calls, [(chunk, "Math") for chunk in self.chunks])
        self.assertEqual(self.sent_texts, [chunk + MEMORY for chunk in self.chunks])

    def test_memory_stage_is_reported_only_when_chosen(self) -> None:
        for choice in (False, True):
            with self.subTest(include=choice):
                stages: list[str] = []
                real_update = self.app.state.generation_service.repository.update_job

                def record(job_id, **fields):
                    stages.append(fields.get("stage", ""))
                    real_update(job_id, **fields)

                with patch.object(self.app.state.generation_service.repository, "update_job", record):
                    self.run_deck(deckName=f"Deck {choice}", includeSubjectMemory=choice)
                self.assertEqual("retrieving_memory" in stages, choice)

    def test_memory_stage_is_reported_for_notes_only_when_chosen(self) -> None:
        for choice in (False, True):
            with self.subTest(include=choice):
                stages: list[str] = []
                repository = self.app.state.note_service.repository
                real_update = repository.update_note_job

                def record(job_id, **fields):
                    stages.append(fields.get("stage", ""))
                    real_update(job_id, **fields)

                with patch.object(repository, "update_note_job", record):
                    self.run_note(title=f"Note {choice}", includeSubjectMemory=choice)
                self.assertEqual("retrieving_memory" in stages, choice)

    def test_health_answers_ok_without_starting_course_memory(self) -> None:
        with patch.dict("os.environ", {"GROQ_API_KEY": "test-only"}):
            response = self.client.get("/api/v1/health")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "ok")

    def test_request_without_the_field_means_false(self) -> None:
        self.assertFalse(GenerationRequest(deck_name="D", subject="S", module_ids=["m"], total_questions=1).include_subject_memory)
        self.assertFalse(NoteRequest(title="T", subject="S", module_ids=["m"]).include_subject_memory)
        job = self.run_deck()
        self.assertEqual(job["status"], "complete", job)
        with closing(sqlite3.connect(self.settings.database_path)) as connection:
            stored = connection.execute("SELECT include_subject_memory FROM generation_jobs").fetchone()
        self.assertEqual(stored, (0,))

    def test_failed_validation_saves_no_memory(self) -> None:
        self.cards = []
        self.assertEqual(self.run_deck()["status"], "failed")
        self.assertEqual(self.saved_memory, [])

    def test_memory_saved_after_the_deck_and_the_note(self) -> None:
        self.run_deck()
        self.run_note()
        self.assertEqual(
            [(name, subject) for name, subject, _ in self.saved_memory], [("Finals", "Math")] * 2
        )

    def test_a_memory_failure_keeps_the_finished_deck(self) -> None:
        self.memory_error = RuntimeError("chroma is down")
        job = self.run_deck()
        self.assertEqual(job["status"], "complete", job)
        self.assertIsInstance(job["deckId"], int)

    def test_a_memory_failure_keeps_the_finished_note(self) -> None:
        self.memory_error = RuntimeError("chroma is down")
        job = self.run_note()
        self.assertEqual(job["status"], "complete", job)
        self.assertIsInstance(job["noteId"], int)

    def test_worker_killed_saving_memory_does_not_duplicate_the_deck(self) -> None:
        class WorkerKilled(BaseException):
            pass

        self.memory_error = WorkerKilled()
        body = {
            "deckName": "Finals", "subject": "Math", "moduleIds": [self.module_id],
            "questionStyle": "mixed", "totalQuestions": 3,
        }
        job_id = self.client.post("/api/v1/generation-jobs", json=body).json()["id"]
        service = self.app.state.generation_service
        with self.assertRaises(WorkerKilled):
            service.run_pending_once()

        self.memory_error = None
        service.run_pending_once()

        self.assertEqual(len(DeckRepository(self.settings.database_path).list()), 1)
        job = self.client.get(f"/api/v1/generation-jobs/{job_id}").json()
        self.assertEqual(job["status"], "complete", job)

    def test_worker_killed_saving_memory_does_not_duplicate_the_note(self) -> None:
        class WorkerKilled(BaseException):
            pass

        self.memory_error = WorkerKilled()
        body = {"title": "Finals", "subject": "Math", "moduleIds": [self.module_id]}
        job_id = self.client.post("/api/v1/note-jobs", json=body).json()["id"]
        service = self.app.state.note_service
        with self.assertRaises(WorkerKilled):
            service.run_pending_once()

        self.memory_error = None
        service.run_pending_once()

        notes = self.client.get("/api/v1/notes")
        self.assertEqual(notes.status_code, 200, notes.text)
        self.assertEqual(len(notes.json()), 1)
        job = self.client.get(f"/api/v1/note-jobs/{job_id}").json()
        self.assertEqual(job["status"], "complete", job)


class JobTableMigrationTests(unittest.TestCase):
    def test_old_job_rows_get_the_column_with_default_zero(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "old.db"
            with closing(sqlite3.connect(path)) as connection:
                connection.executescript(
                    """
                    CREATE TABLE generation_jobs (
                        id TEXT PRIMARY KEY, deck_name TEXT NOT NULL, subject TEXT NOT NULL,
                        module_ids TEXT NOT NULL, question_style TEXT NOT NULL,
                        total_questions INTEGER NOT NULL, status TEXT NOT NULL, stage TEXT NOT NULL
                    );
                    CREATE TABLE note_jobs (
                        id TEXT PRIMARY KEY, title TEXT NOT NULL, subject TEXT NOT NULL,
                        module_ids TEXT NOT NULL, depth TEXT NOT NULL, status TEXT NOT NULL,
                        stage TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0
                    );
                    INSERT INTO generation_jobs VALUES ('g', 'D', 'S', '[]', 'mixed', 3, 'queued', 'queued');
                    INSERT INTO note_jobs VALUES ('n', 'T', 'S', '[]', 'standard', 'queued', 'queued', 0);
                    """
                )
                connection.commit()
            repository = ApiRepository(path)
            self.assertEqual(repository.get_job("g")["include_subject_memory"], 0)
            self.assertEqual(repository.get_note_job("n")["include_subject_memory"], 0)


class CourseMemoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.embedding = FakeEmbedding()
        collection = chromadb.EphemeralClient().create_collection(
            name=f"memory-{id(self)}", embedding_function=self.embedding
        )
        self.memory = CourseMemory(collection)

    def stored(self, subject: str) -> list[str]:
        return sorted(self.memory.collection.get(where={"subject": subject})["ids"])

    def test_same_deck_name_in_two_subjects_keeps_both(self) -> None:
        self.memory.add_to_memory("Finals", "Math", ["limits", "sums"])
        self.memory.add_to_memory("Finals", "Physics", ["force", "energy"])
        self.assertEqual(len(self.stored("math")), 2)
        self.assertEqual(len(self.stored("physics")), 2)
        self.assertEqual(self.memory.collection.count(), 4)

    def test_subject_is_cleaned_before_it_is_used_in_ids(self) -> None:
        self.memory.add_to_memory("Finals", "  Math ", ["limits"])
        self.memory.add_to_memory("Finals", "math", ["limits again"])
        self.assertEqual(self.stored("math"), ["math_Finals_chunk_0"])

    def test_saving_a_source_again_leaves_only_the_new_chunks(self) -> None:
        self.memory.add_to_memory("Finals", "Math", ["one", "two", "three"])
        self.memory.add_to_memory("Finals", "Math", ["only"])
        self.assertEqual(self.memory.collection.get()["documents"], ["only"])

    def test_saving_a_source_again_keeps_other_sources_in_the_subject(self) -> None:
        self.memory.add_to_memory("Midterm", "Math", ["kept"])
        self.memory.add_to_memory("Finals", "Math", ["one", "two"])
        self.memory.add_to_memory("Finals", "Math", ["new"])
        self.assertEqual(sorted(self.memory.collection.get()["documents"]), ["kept", "new"])

    def test_chunks_stored_under_old_ids_are_still_found_and_replaced(self) -> None:
        self.memory.collection.upsert(
            ids=["Finals_chunk_0", "Finals_chunk_1"], documents=["old zero", "old one"],
            metadatas=[{"source": "Finals", "subject": "math"}] * 2,
        )
        self.assertIn("old zero", self.memory.get_historical_context("anything", "Math"))
        self.memory.add_to_memory("Finals", "Math", ["new"])
        self.assertEqual(self.memory.collection.get()["documents"], ["new"])

    def test_chunks_are_embedded_in_batches_of_at_most_16(self) -> None:
        self.embedding.batch_sizes.clear()
        self.memory.add_to_memory("Big", "Math", [f"chunk {i}" for i in range(40)])
        self.assertEqual(self.memory.collection.count(), 40)
        self.assertEqual(self.embedding.batch_sizes, [EMBED_BATCH_SIZE, EMBED_BATCH_SIZE, 8])
        self.assertEqual(EMBED_BATCH_SIZE, 16)


class TextModelReuseTests(unittest.TestCase):
    def test_the_text_model_is_built_once_for_many_calls(self) -> None:
        built = []

        class FakeModel:
            def __init__(self) -> None:
                built.append(self)

            def __call__(self, texts):
                return [[0.0] for _ in texts]

        path = "chromadb.utils.embedding_functions.onnx_mini_lm_l6_v2.ONNXMiniLM_L6_V2"
        with patch(path, FakeModel), patch("rag_engine._text_model", None):
            _reusing_default_embedding()(["a"])
            embedding = _reusing_default_embedding()
            embedding(["b"])
        self.assertEqual(len(built), 1)
        self.assertEqual(embedding.name(), "default")


class ComposeTests(unittest.TestCase):
    def test_api_service_does_not_start_course_memory(self) -> None:
        for path in ("deploy/production/compose.production.yaml", "compose.staging.yaml"):
            with self.subTest(path=path):
                text = (PROJECT_ROOT / path).read_text(encoding="utf-8")
                api_service = text.split("\n  api:", 1)[1].split("\n  worker:", 1)[0]
                self.assertIn('ANDYHUB_INITIALIZE_COURSE_MEMORY: "false"', api_service)
                self.assertNotIn('ANDYHUB_INITIALIZE_COURSE_MEMORY: "true"', api_service)


if __name__ == "__main__":
    unittest.main()
