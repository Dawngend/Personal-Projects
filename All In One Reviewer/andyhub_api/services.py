"""API orchestration services; extraction, prompts, and SQL remain outside routes."""

from __future__ import annotations

from collections import deque
import hashlib
import json
import logging
from pathlib import Path
import random
import re
import threading
import time
from typing import Callable
from uuid import uuid4
from zipfile import BadZipFile, ZipFile

from fastapi import HTTPException, UploadFile
from pydantic import ValidationError

from extractor import PdfPageLimitError, process_module_file_v2
from generator import (
    MODEL_NAME,
    GenerationDependencies,
    _chunk_text,
    _get_client,
    get_andy_note_prompt,
    get_andy_prompt,
    persist_valid_cards,
    prepare_custom_deck,
    validate_generated_cards,
)
from grading import (
    accepted_answers,
    decode_card_options,
    grade_enumeration_result,
    grade_problem_answer,
    is_code_blank,
    needed_item_count,
    problem_payload,
)
from repositories import Card, CardRepository, Deck, DeckRepository

from . import study
from .persistence import ApiRepository, ChatMessageRow, StoredModule
from .schemas import (
    ChatAction,
    ChatMessage,
    Comparison,
    CramItem,
    DeckDetail,
    DeckProgress,
    DeckReference,
    DeckSummary,
    EnumerationCard,
    Formula,
    GenerationJob,
    GenerationRequest,
    GradeResult,
    MemoryAid,
    MissedCard,
    ModuleItem,
    ModuleRef,
    MultipleChoiceCard,
    NoteContent,
    NoteDetail,
    NoteJob,
    NoteRequest,
    NoteSection,
    NoteSummary,
    ProblemCard,
    QuizCard,
    QuizSession,
    RevealResult,
    SelfCheck,
    SessionSummary,
    TodayDeck,
    TodayReview,
)
from .settings import Settings
from .structured_logging import log_event


ALLOWED_UPLOADS = {
    ".pdf": "application/pdf",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}

LOGGER = logging.getLogger("andyhub.jobs")


def _not_found(kind: str) -> HTTPException:
    return HTTPException(status_code=404, detail={"code": "not_found", "message": f"{kind} was not found"})


def _valid_upload_content(path: Path, extension: str) -> bool:
    if extension == ".pdf":
        with path.open("rb") as source:
            return b"%PDF-" in source.read(1024)

    try:
        with ZipFile(path) as archive:
            entries = archive.infolist()
            if len(entries) > 10_000:
                return False
            archive.getinfo("[Content_Types].xml")
            return (
                any(entry.filename.startswith("ppt/") for entry in entries)
                and sum(entry.file_size for entry in entries) <= 200 * 1024 * 1024
            )
    except (BadZipFile, KeyError, NotImplementedError, UnicodeDecodeError):
        return False


def _attempt_resolved(attempt: dict | None) -> bool:
    return bool(attempt and (
        attempt["status"] == "correct"
        or (attempt["pass_index"] is None and attempt["revealed"])
    ))


def _extra_or_order_feedback(unmatched_entries: list[str]) -> str:
    if not unmatched_entries:
        return "Right items, but not in the order asked."
    if len(unmatched_entries) == 1:
        return f"One answer does not belong: {unmatched_entries[0]}."
    return f"{len(unmatched_entries)} answers do not belong: {', '.join(unmatched_entries)}."


def safe_card(card: Card) -> QuizCard:
    if card.card_type == "multiple_choice":
        options = decode_card_options(card.options)
        return MultipleChoiceCard(id=card.id, type="multiple_choice", question=card.question, options=options if isinstance(options, list) else [])
    if card.card_type == "enumeration":
        items = decode_card_options(card.options)
        if not isinstance(items, list):
            items = decode_card_options(card.correct_answer)
        items = items if isinstance(items, list) else []
        return EnumerationCard(id=card.id, type="enumeration", question=card.question, expected_count=needed_item_count(items, card.question))
    if card.card_type == "problem":
        return ProblemCard(id=card.id, type="problem", question=card.question, answer_format_hint="Final answer (scalar/text auto-grading)")
    raise HTTPException(status_code=500, detail={"code": "unsupported_card", "message": "Stored card type is unsupported"})


def _valid_items(raw: object, model: type) -> list:
    """Keep only the independently valid items of an optional list; a bad item never costs its section."""
    if not isinstance(raw, list):
        return []
    kept = []
    for item in raw:
        try:
            kept.append(model.model_validate(item))
        except ValidationError:
            continue
    return kept


def validate_generated_note(payloads: list[dict]) -> tuple[NoteContent, int, int]:
    """Retain independently valid structured note items from provider output."""
    sections: list[NoteSection] = []
    formulas: list[Formula] = []
    self_checks: list[SelfCheck] = []
    cram: list[CramItem] = []
    sections_received = 0
    for payload in payloads:
        if not isinstance(payload, dict):
            continue
        raw_sections = payload.get("sections")
        raw_formulas = payload.get("formula_sheet")
        raw_checks = payload.get("self_check")
        if (
            not isinstance(raw_sections, list)
            or not isinstance(raw_formulas, list)
            or not isinstance(raw_checks, list)
        ):
            continue
        sections_received += len(raw_sections)
        for section in raw_sections:
            if isinstance(section, dict):
                section = {
                    **section,
                    "memory_aids": [m.model_dump() for m in _valid_items(section.get("memory_aids"), MemoryAid)],
                    "comparisons": [c.model_dump() for c in _valid_items(section.get("comparisons"), Comparison)],
                }
            try:
                sections.append(NoteSection.model_validate(section))
            except ValidationError:
                continue
        cram.extend(_valid_items(payload.get("cram_sheet"), CramItem))
        for formula in raw_formulas:
            try:
                formulas.append(Formula.model_validate(formula))
            except ValidationError:
                continue
        for self_check in raw_checks:
            try:
                self_checks.append(SelfCheck.model_validate(self_check))
            except ValidationError:
                continue
    content = NoteContent(sections=sections, formula_sheet=formulas, self_check=self_checks, cram_sheet=cram)
    return content, sections_received, len(sections)


class ModuleService:
    def __init__(self, settings: Settings, repository: ApiRepository) -> None:
        self.settings = settings
        self.repository = repository
        self.settings.uploads_directory.mkdir(parents=True, exist_ok=True)

    def list(self) -> list[ModuleItem]:
        return [self._to_item(module) for module in self.repository.list_modules()]

    async def store(self, upload: UploadFile) -> ModuleItem:
        original = upload.filename or "module"
        filename = re.sub(r"[^A-Za-z0-9._ -]", "_", Path(original).name).strip(". ")
        extension = Path(filename).suffix.lower()
        if not filename or extension not in ALLOWED_UPLOADS:
            raise HTTPException(status_code=415, detail={"code": "unsupported_file", "message": "Only PDF and PPTX modules are supported"})
        if upload.content_type and upload.content_type not in {ALLOWED_UPLOADS[extension], "application/octet-stream"}:
            raise HTTPException(status_code=415, detail={"code": "unsupported_media_type", "message": "Upload media type does not match its extension"})

        staging = self.settings.uploads_directory / f".{uuid4().hex}.upload"
        digest = hashlib.sha256()
        size = 0
        try:
            with staging.open("wb") as target:
                while block := await upload.read(1024 * 1024):
                    size += len(block)
                    if size > self.settings.max_upload_bytes:
                        raise HTTPException(status_code=413, detail={"code": "upload_too_large", "message": "Upload exceeds the configured size limit"})
                    digest.update(block)
                    target.write(block)
            if not _valid_upload_content(staging, extension):
                raise HTTPException(status_code=415, detail={"code": "unsupported_file", "message": "Upload is not a supported PDF or PPTX"})
            content_hash = f"sha256:{digest.hexdigest()}"
            duplicate = self.repository.get_module_by_hash(content_hash)
            if duplicate:
                return self._to_item(duplicate, duplicate=True)
            stored_filename = f"{digest.hexdigest()}{extension}"
            staging.replace(self.settings.uploads_directory / stored_filename)
            module = self.repository.create_module(filename, stored_filename, ALLOWED_UPLOADS[extension], size, content_hash)
            return self._to_item(module)
        finally:
            await upload.close()
            staging.unlink(missing_ok=True)

    def resolve_file(self, module_id: str) -> tuple[StoredModule, Path]:
        module = self.repository.get_module(module_id)
        if not module:
            raise _not_found("Module")
        path = self.settings.uploads_directory / module.stored_filename
        if not path.exists():
            raise _not_found("Module file")
        return module, path

    @staticmethod
    def _to_item(module: StoredModule, duplicate: bool = False) -> ModuleItem:
        return ModuleItem(
            id=module.id, filename=module.filename, media_type=module.media_type,
            size_bytes=module.size_bytes, content_hash=module.content_hash,
            extraction_status=module.extraction_status, duplicate=duplicate,
        )


TUTOR_SYSTEM_PROMPT = (
    "You are Andy, a patient study tutor embedded in AndyHub's Reviewer view. "
    "Answer strictly using the module content provided below; if something is "
    "not covered by it, say so instead of guessing. Keep answers focused and "
    "written for a student reviewing this exact material."
)

CHAT_ACTION_PROMPTS: dict[str, str] = {
    "explain": "Explain the most difficult or easy-to-misunderstand parts of this module in simple terms.",
    "summarize": "Write a concise summary of this module's key points, organized with short headings.",
    "fill_gaps": "Identify concepts this module mentions but under-explains, and fill in the missing context a student would need.",
}

#: Characters of extracted module text sent as context per chat turn. Generous
#: enough for a full module chapter while leaving headroom in the model's
#: context window for chat history and the reply itself.
CHAT_CONTEXT_CHARS = 24000


class ChatService:
    def __init__(
        self, settings: Settings, repository: ApiRepository, module_service: ModuleService,
        *, clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.settings = settings
        self.repository = repository
        self.module_service = module_service
        self._clock = clock
        self._request_times: deque[float] = deque()
        self._rate_lock = threading.Lock()

    def check_rate_limit(self) -> None:
        with self._rate_lock:
            now = self._clock()
            while self._request_times and self._request_times[0] <= now - 60:
                self._request_times.popleft()
            if len(self._request_times) >= self.settings.chat_requests_per_minute:
                raise HTTPException(status_code=429, detail={"code": "rate_limited", "message": "Tutor chat rate limit reached"})
            self._request_times.append(now)

    def history(self, module_id: str) -> list[ChatMessage]:
        if not self.repository.get_module(module_id):
            raise _not_found("Module")
        return [self._to_message(row) for row in self.repository.list_chat_messages(module_id)]

    def stream_reply(self, module_id: str, message: str, action: ChatAction | None):
        """Yield assistant reply chunks as they arrive, then persist the full turn."""
        _, file_path = self.module_service.resolve_file(module_id)
        try:
            module_text = process_module_file_v2(str(file_path))[:CHAT_CONTEXT_CHARS]
        except PdfPageLimitError as exc:
            yield str(exc)
            return
        history = self.repository.list_chat_messages(module_id)

        self.repository.append_chat_message(module_id, "user", message)

        user_turn = message if action is None else f"{CHAT_ACTION_PROMPTS[action]}\n\n{message}".strip()
        system_prompt = f"{TUTOR_SYSTEM_PROMPT}\n\n--- MODULE CONTENT ---\n{module_text}"
        messages = [{"role": "system", "content": system_prompt}]
        for row in history[-10:]:
            messages.append({"role": row.role, "content": row.content})
        messages.append({"role": "user", "content": user_turn})

        client = _get_client()
        stream = client.chat.completions.create(
            model=MODEL_NAME,
            messages=messages,
            temperature=0.4,
            stream=True,
        )
        collected: list[str] = []
        for chunk in stream:
            delta = chunk.choices[0].delta.content if chunk.choices else None
            if delta:
                collected.append(delta)
                yield delta
        self.repository.append_chat_message(module_id, "assistant", "".join(collected))

    @staticmethod
    def _to_message(row: ChatMessageRow) -> ChatMessage:
        return ChatMessage(id=row.id, role=row.role, content=row.content, created_at=row.created_at)


class DeckService:
    def __init__(self, database_path: Path, module_lookup: Callable[[str], StoredModule | None] | None = None) -> None:
        self.decks = DeckRepository(database_path)
        self.cards = CardRepository(database_path)
        self.module_lookup = module_lookup

    def list(self, subject: str | None = None, search: str | None = None, limit: int = 50) -> list[DeckSummary]:
        decks = self.decks.list()
        if subject:
            decks = [deck for deck in decks if deck.subject.casefold() == subject.casefold()]
        if search:
            needle = search.casefold()
            decks = [deck for deck in decks if needle in deck.name.casefold() or needle in deck.subject.casefold()]
        counts, progress = self.cards.study_counts_by_deck(study.today().isoformat())
        return [self._summary(deck, counts.get(deck.id, {}), progress.get(deck.id, {})) for deck in decks[:limit]]

    def get(self, deck_id: int, include_cards: bool = False) -> DeckDetail:
        deck = self.decks.get(deck_id)
        if not deck:
            raise _not_found("Deck")
        counts, progress = self.cards.study_counts_by_deck(study.today().isoformat(), deck_id)
        summary = self._summary(deck, counts.get(deck.id, {}), progress.get(deck.id, {}))
        return DeckDetail(**summary.model_dump(), cards=[safe_card(card) for card in self.cards.list_for_deck(deck.id)] if include_cards else None)

    def today(self) -> TodayReview:
        date = study.today().isoformat()
        decks = [
            TodayDeck(
                **row,
                session_size=min(row["due"], study.DAILY_REVIEW_LIMIT),
                catch_up_days=study.catch_up_days(row["due"]),
            )
            for row in self.cards.due_decks(date)
        ]
        return TodayReview(date=date, due_count=sum(deck.due for deck in decks), decks=decks)

    def _summary(self, deck: Deck, counts: dict[str, tuple[int, int]], progress: dict[str, int]) -> DeckSummary:
        question_types = {kind: counts.get(kind, (0, 0))[0] for kind in ("multiple_choice", "enumeration", "problem")}
        modules = [item.strip() for item in deck.modules_included.split(",") if item.strip()]
        module_refs = self._module_refs(deck)
        return DeckSummary(
            id=deck.id, name=deck.name, subject=deck.subject, modules=modules, module_refs=module_refs,
            card_count=sum(count for count, _ in counts.values()), question_types=question_types,
            total_misses=sum(misses for _, misses in counts.values()),
            progress=DeckProgress(**{key: progress.get(key, 0) for key in ("new", "learning", "mastered", "due")}),
        )

    def _module_refs(self, deck: Deck) -> list[ModuleRef] | None:
        if not deck.module_ids or not self.module_lookup:
            return None
        modules = [self.module_lookup(module_id) for module_id in json.loads(deck.module_ids)]
        return [ModuleRef(id=module.id, filename=module.filename) for module in modules if module is not None]


def _remember_chunks(deps: GenerationDependencies, name: str, subject: str, chunks: list[str]) -> None:
    """Save memory after the deck or note exists; a memory failure must not undo it."""
    try:
        deps.add_memory(name, subject, list(chunks))
    except Exception as exc:
        log_event(LOGGER, "course_memory_save_failed", service="worker", error_code=type(exc).__name__)


class GenerationService:
    def __init__(
        self, settings: Settings, repository: ApiRepository,
        dependencies_factory: Callable[[], GenerationDependencies],
        work_lock: threading.Lock | None = None,
    ) -> None:
        self.settings = settings
        self.repository = repository
        self.decks = DeckRepository(settings.database_path)
        self.dependencies_factory = dependencies_factory
        self._work_lock = work_lock or threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def submit(self, request: GenerationRequest) -> GenerationJob:
        missing = [module_id for module_id in request.module_ids if not self.repository.get_module(module_id)]
        if missing:
            raise HTTPException(status_code=422, detail={"code": "unknown_modules", "message": "One or more module IDs do not exist", "details": {"module_ids": missing}})
        job_id = self.repository.create_job(request, max_active_jobs=self.settings.max_active_jobs)
        if job_id is None:
            raise HTTPException(status_code=429, detail={"code": "queue_full", "message": "Generation job queue is full"})
        return self.job(job_id)

    def job(self, job_id: str) -> GenerationJob:
        row = self.repository.get_job(job_id)
        if not row:
            raise _not_found("Generation job")
        return GenerationJob(**row)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._worker_loop, name="andyhub-generation-worker", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)

    @property
    def is_running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def run_pending_once(self) -> bool:
        job = self.repository.claim_next_job()
        if not job:
            return False
        started = time.perf_counter()
        log_event(LOGGER, "generation_job_started", service="worker", job_id=job["id"])
        try:
            modules = [self.repository.get_module(module_id) for module_id in json.loads(job["module_ids"])]
            if any(module is None for module in modules):
                raise ValueError("A selected module no longer exists")
            resolved = [module for module in modules if module is not None]
            deps = self.dependencies_factory()
            self._update_job(job["id"], stage="extracting", progress=10, message="Extracting selected modules")
            preparation = prepare_custom_deck(
                # Read by stored_filename (the content hash the upload was
                # written as), not by the user's display name. uploads/ is the
                # same directory the legacy Streamlit app filled with files
                # named after their originals, so a display-name lookup either
                # missed entirely or, worse, matched a stale legacy file and
                # built the deck from the wrong document.
                [module.stored_filename for module in resolved],
                display_names=[module.filename for module in resolved],
                extract_file=deps.extract_file,
                uploads_directory=str(self.settings.uploads_directory),
                report=lambda _: None,
            )
            if preparation is None:
                raise ValueError("No usable text was extracted from the selected modules")
            if job["include_subject_memory"]:
                self._update_job(job["id"], stage="retrieving_memory", progress=25, message="Preparing subject memory")
            client = deps.create_client()
            raw_cards: list[dict] = []
            per_chunk = -(-job["total_questions"] // len(preparation.chunks))
            for index, chunk in enumerate(preparation.chunks, start=1):
                self._update_job(
                    job["id"], stage="generating", progress=25 + int(55 * (index - 1) / len(preparation.chunks)),
                    message=f"Generating questions from module chunk {index} of {len(preparation.chunks)}", cards_received=len(raw_cards),
                )
                context = deps.get_context(chunk, job["subject"]) if job["include_subject_memory"] else ""
                raw_cards.extend(deps.query_cards(client, chunk + context, get_andy_prompt(per_chunk, job["question_style"])))
                if index < len(preparation.chunks):
                    deps.sleep(2)
            self._update_job(job["id"], stage="validating", progress=85, message="Validating generated cards", cards_received=len(raw_cards))
            valid_cards = validate_generated_cards(raw_cards, job["total_questions"])
            if not valid_cards:
                raise ValueError("The generator returned no valid cards")
            self._update_job(job["id"], stage="saving", progress=95, message="Saving deck", cards_valid=len(valid_cards))
            deck_id = persist_valid_cards(
                deck_name=job["deck_name"], subject=job["subject"], selected_files=preparation.selected_files,
                valid_cards=valid_cards, persist_deck=deps.persist_deck,
            )
            self.decks.set_module_ids(deck_id, [module.id for module in resolved])
            _remember_chunks(deps, job["deck_name"], job["subject"], preparation.chunks)
            self._update_job(job["id"], status="complete", stage="complete", progress=100, message="Deck ready", cards_received=len(raw_cards), cards_valid=len(valid_cards), deck_id=deck_id)
            log_event(
                LOGGER,
                "generation_job_completed",
                service="worker",
                job_id=job["id"],
                stage="complete",
                duration_ms=round((time.perf_counter() - started) * 1000, 2),
                cards_received=len(raw_cards),
                cards_valid=len(valid_cards),
            )
        except Exception as exc:
            self._update_job(job["id"], status="failed", stage="failed", message="Generation failed", error=str(exc)[:500])
            log_event(
                LOGGER,
                "generation_job_failed",
                service="worker",
                job_id=job["id"],
                stage="failed",
                duration_ms=round((time.perf_counter() - started) * 1000, 2),
                error_code=type(exc).__name__,
            )
        return True

    def _update_job(self, job_id: str, **fields: object) -> None:
        self.repository.update_job(job_id, **fields)
        safe_fields = {
            key: value
            for key, value in fields.items()
            if key
            in {
                "status",
                "stage",
                "progress",
                "cards_received",
                "cards_valid",
                "deck_id",
            }
        }
        log_event(
            LOGGER,
            "generation_job_progress",
            service="worker",
            job_id=job_id,
            **safe_fields,
        )

    def _worker_loop(self) -> None:
        while not self._stop.is_set():
            with self._work_lock:
                worked = self.run_pending_once()
            if not worked:
                self._stop.wait(0.5)


class NoteService:
    def __init__(
        self, settings: Settings, repository: ApiRepository,
        dependencies_factory: Callable[[], GenerationDependencies],
        work_lock: threading.Lock | None = None,
    ) -> None:
        self.settings = settings
        self.repository = repository
        self.dependencies_factory = dependencies_factory
        self._work_lock = work_lock or threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def submit(self, request: NoteRequest) -> NoteJob:
        missing = [module_id for module_id in request.module_ids if not self.repository.get_module(module_id)]
        if missing:
            raise HTTPException(status_code=422, detail={"code": "unknown_modules", "message": "One or more module IDs do not exist", "details": {"module_ids": missing}})
        job_id = self.repository.create_note_job(request, max_active_jobs=self.settings.max_active_jobs)
        if job_id is None:
            raise HTTPException(status_code=429, detail={"code": "queue_full", "message": "Note job queue is full"})
        return self.job(job_id)

    def job(self, job_id: str) -> NoteJob:
        row = self.repository.get_note_job(job_id)
        if not row:
            raise _not_found("Note job")
        return NoteJob(**row)

    def list(self) -> list[NoteSummary]:
        return [self._summary(row) for row in self.repository.list_notes()]

    def get(self, note_id: int) -> NoteDetail:
        row = self.repository.get_note(note_id)
        if not row:
            raise _not_found("Note")
        return NoteDetail(
            **self._summary(row).model_dump(),
            content=NoteContent.model_validate(json.loads(row["content"])),
        )

    def delete(self, note_id: int) -> None:
        if not self.repository.delete_note(note_id):
            raise _not_found("Note")

    @staticmethod
    def _summary(row: dict) -> NoteSummary:
        return NoteSummary(
            id=row["id"], title=row["title"], subject=row["subject"],
            module_ids=json.loads(row["module_ids"]), created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._worker_loop, name="andyhub-note-worker", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)

    @property
    def is_running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def run_pending_once(self) -> bool:
        job = self.repository.claim_next_note_job()
        if not job:
            return False
        started = time.perf_counter()
        log_event(LOGGER, "note_job_started", service="worker", job_id=job["id"])
        try:
            modules = [self.repository.get_module(module_id) for module_id in json.loads(job["module_ids"])]
            if any(module is None for module in modules):
                raise ValueError("A selected module no longer exists")
            resolved = [module for module in modules if module is not None]
            deps = self.dependencies_factory()
            if deps.query_notes is None:
                raise RuntimeError("Structured note generation is not configured")
            self._update_job(job["id"], stage="extracting", progress=10, message="Extracting selected modules")
            preparation = prepare_custom_deck(
                [module.stored_filename for module in resolved],
                display_names=[module.filename for module in resolved],
                extract_file=deps.extract_file,
                uploads_directory=str(self.settings.uploads_directory),
                report=lambda _: None,
            )
            if preparation is None:
                raise ValueError("No usable text was extracted from the selected modules")
            if job["include_subject_memory"]:
                self._update_job(job["id"], stage="retrieving_memory", progress=25, message="Preparing subject memory")
            client = deps.create_client()
            raw_notes: list[dict] = []
            prompt = get_andy_note_prompt(job["depth"], list(preparation.selected_files))
            for index, chunk in enumerate(preparation.chunks, start=1):
                self._update_job(
                    job["id"], stage="generating",
                    progress=25 + int(55 * (index - 1) / len(preparation.chunks)),
                    message=f"Generating notes from module chunk {index} of {len(preparation.chunks)}",
                    sections_received=sum(
                        len(item.get("sections", [])) for item in raw_notes
                        if isinstance(item, dict) and isinstance(item.get("sections"), list)
                    ),
                )
                context = deps.get_context(chunk, job["subject"]) if job["include_subject_memory"] else ""
                raw_notes.append(deps.query_notes(client, chunk + context, prompt))
                if index < len(preparation.chunks):
                    deps.sleep(2)
            received = sum(
                len(item.get("sections", [])) for item in raw_notes
                if isinstance(item, dict) and isinstance(item.get("sections"), list)
            )
            self._update_job(job["id"], stage="validating", progress=85, message="Validating generated sections", sections_received=received)
            content, received, valid = validate_generated_note(raw_notes)
            self._update_job(job["id"], stage="saving", progress=95, message="Saving generated notes", sections_received=received, sections_valid=valid)
            note_id = self.repository.create_note(
                job["title"], job["subject"], [module.id for module in resolved],
                content.model_dump(mode="json"),
            )
            _remember_chunks(deps, job["title"], job["subject"], preparation.chunks)
            self._update_job(
                job["id"], status="complete", stage="complete", progress=100,
                message="Notes ready", sections_received=received, sections_valid=valid,
                note_id=note_id,
            )
            log_event(
                LOGGER, "note_job_completed", service="worker", job_id=job["id"],
                stage="complete", duration_ms=round((time.perf_counter() - started) * 1000, 2),
                sections_received=received, sections_valid=valid,
            )
        except Exception as exc:
            self._update_job(job["id"], status="failed", stage="failed", message="Note generation failed", error=str(exc)[:500])
            log_event(
                LOGGER, "note_job_failed", service="worker", job_id=job["id"],
                stage="failed", duration_ms=round((time.perf_counter() - started) * 1000, 2),
                error_code=type(exc).__name__,
            )
        return True

    def _update_job(self, job_id: str, **fields: object) -> None:
        self.repository.update_note_job(job_id, **fields)
        safe_fields = {
            key: value for key, value in fields.items()
            if key in {"status", "stage", "progress", "sections_received", "sections_valid", "note_id"}
        }
        log_event(LOGGER, "note_job_progress", service="worker", job_id=job_id, **safe_fields)

    def _worker_loop(self) -> None:
        while not self._stop.is_set():
            with self._work_lock:
                worked = self.run_pending_once()
            if not worked:
                self._stop.wait(0.5)


class QuizService:
    def __init__(self, repository: ApiRepository, database_path: Path) -> None:
        self.repository = repository
        self.decks = DeckRepository(database_path)
        self.cards = CardRepository(database_path)

    def create(self, deck_id: int, mode: str, from_session_id: str | None = None) -> QuizSession:
        deck = self.decks.get(deck_id)
        if not deck:
            raise _not_found("Deck")
        if mode == "missed" and from_session_id is not None:
            source = self.repository.get_session(from_session_id)
            if not source:
                raise _not_found("Quiz session")
            if source["deck_id"] != deck_id:
                raise HTTPException(
                    status_code=422,
                    detail={"code": "deck_mismatch", "message": "The quiz session belongs to another deck"},
                )
            card_ids = self.repository.missed_card_ids(from_session_id, deck_id)
        else:
            cards = self.cards.list_for_deck(deck_id)
            today = study.today().isoformat()
            due_cards = [card for card in cards if study.is_due(card, today)]
            if mode == "missed":
                card_ids = [card.id for card in cards if card.last_result == "wrong"]
            elif mode == "due":
                card_ids = [card.id for card in study.cards_for_today(due_cards)]
            elif mode == "new":
                if len(due_cards) > study.DAILY_REVIEW_LIMIT:
                    raise HTTPException(
                        status_code=422,
                        detail={"code": "too_many_due", "message": f"New cards wait until this deck has {study.DAILY_REVIEW_LIMIT} or fewer due cards."},
                    )
                card_ids = [card.id for card in cards if card.srs_box == 0]
            else:
                card_ids = [card.id for card in cards]
        # A trimmed due session keeps its priority order; everything else is shuffled.
        if not (mode == "due" and len(due_cards) > study.DAILY_REVIEW_LIMIT):
            random.SystemRandom().shuffle(card_ids)
        if not card_ids:
            message = "No cards match this quiz mode"
            if mode == "due":
                message = "Nothing is due in this deck today. Use Start all to study every card."
            elif mode == "new":
                message = "There are no new cards in this deck. Use Start all to study every card."
            raise HTTPException(status_code=422, detail={"code": "empty_session", "message": message})
        return self._view(self.repository.create_session(deck_id, mode, card_ids))

    def get(self, session_id: str) -> QuizSession:
        return self._view(session_id)

    def grade(self, session_id: str, card_id: int, answer_type: str, value: str) -> GradeResult:
        session, card = self._current(session_id, card_id)
        if answer_type != card.card_type:
            raise HTTPException(status_code=422, detail={"code": "answer_type_mismatch", "message": "Answer type does not match the current card"})
        caught: list[str] | None = None
        missed: list[str] | None = None
        expected_answer: str | None = None
        steps: list[str] | None = None
        matched_tier: str | None = None
        retry_feedback = "Not correct yet; try again or reveal the worked solution."
        if card.card_type == "multiple_choice":
            correct = value == card.correct_answer
        elif card.card_type == "enumeration":
            expected = decode_card_options(card.options)
            if not isinstance(expected, list):
                expected = decode_card_options(card.correct_answer)
            result = grade_enumeration_result(value, expected if isinstance(expected, list) else [], card.question)
            correct = result.correct
            caught = result.caught
            # "Name two" is complete with two items, so nothing is missing then.
            missed = [] if result.enough else result.missed
            if result.enough:
                retry_feedback = _extra_or_order_feedback(result.unmatched_entries)
        else:
            options = decode_card_options(card.options)
            expected_answer, steps = problem_payload(options, card.correct_answer)
            for key in [expected_answer, *accepted_answers(options)]:
                outcome = grade_problem_answer(value, key, case_sensitive=is_code_blank(card.question, key))
                if outcome.matched:
                    break
            # Keep a real bool for storage and the response; the tier travels
            # alongside it rather than inside it.
            correct = outcome.matched
            matched_tier = outcome.tier if outcome.matched else None
        self.repository.record_attempt(session_id, card_id, correct)
        attempt = self.repository.attempt_for_current_card(session_id, card_id)
        complete = _attempt_resolved(attempt)
        if correct:
            feedback = "Correct."
        elif complete:
            feedback = "This card is already resolved; your earlier result stands."
        else:
            feedback = retry_feedback
        return GradeResult(
            correct=correct, complete=complete, feedback=feedback,
            caught_items=caught, missed_items=missed, expected_answer=expected_answer, solution_steps=steps if correct else None,
            matched_tier=matched_tier,
        )

    def reveal(self, session_id: str, card_id: int) -> RevealResult:
        _, card = self._current(session_id, card_id)
        if card.card_type != "problem":
            raise HTTPException(status_code=422, detail={"code": "reveal_not_available", "message": "Only problem cards have worked solutions"})
        answer, steps = problem_payload(decode_card_options(card.options), card.correct_answer)
        self.repository.record_attempt(session_id, card_id, False, revealed=True)
        return RevealResult(expected_answer=answer, solution_steps=steps)

    def advance(self, session_id: str) -> QuizSession:
        session = self.repository.get_session(session_id)
        if not session:
            raise _not_found("Quiz session")
        order = json.loads(session["card_order"])
        if session["current_index"] < len(order):
            attempt = self.repository.attempt_for_current_card(session_id, order[session["current_index"]])
            if not _attempt_resolved(attempt):
                raise HTTPException(status_code=409, detail={"code": "card_not_resolved", "message": "Answer correctly or reveal the solution before advancing"})
        self.repository.advance(session_id)
        return self._view(session_id)

    def summary(self, session_id: str) -> SessionSummary:
        data = self.repository.summary(session_id)
        card_order = json.loads(data["session"]["card_order"])
        attempts = data["attempts"]
        missed_ids = [item["card_id"] for item in attempts if item["wrong_count"] > 0]
        return SessionSummary(
            total_questions=len(card_order),
            attempted=len(attempts),
            correct=sum(item["status"] == "correct" and not item["revealed"] for item in attempts),
            unique_cards=len(set(card_order)),
            first_try_correct=sum(item["wrong_count"] == 0 and not item["revealed"] for item in attempts),
            missed_card_ids=missed_ids,
            missed_cards=[
                MissedCard(id=item["card_id"], prompt=item["prompt"])
                for item in attempts if item["wrong_count"] > 0 and item["prompt"] is not None
            ],
            revealed_card_ids=[item["card_id"] for item in attempts if item["revealed"]],
            complete=bool(data["session"]["completed"]),
        )

    def _current(self, session_id: str, card_id: int) -> tuple[dict, Card]:
        session = self.repository.get_session(session_id)
        if not session:
            raise _not_found("Quiz session")
        order = json.loads(session["card_order"])
        if session["completed"] or session["current_index"] >= len(order) or order[session["current_index"]] != card_id:
            raise HTTPException(status_code=409, detail={"code": "not_current_card", "message": "Only the current card can be answered"})
        card = self.cards.get(card_id)
        if not card:
            raise _not_found("Card")
        return session, card

    def _view(self, session_id: str) -> QuizSession:
        session = self.repository.get_session(session_id)
        if not session:
            raise _not_found("Quiz session")
        deck = self.decks.get(session["deck_id"])
        if not deck:
            raise _not_found("Deck")
        order = json.loads(session["card_order"])
        current = None
        if not session["completed"] and session["current_index"] < len(order):
            card = self.cards.get(order[session["current_index"]])
            if card:
                current = safe_card(card)
                if isinstance(current, MultipleChoiceCard):
                    random.Random(f"{session_id}:{card.id}").shuffle(current.options)
        # A future entry is a queued return only if its card has already appeared.
        seen = set(order[:session["current_index"] + 1])
        requeued = sum(card_id in seen for card_id in order[session["current_index"] + 1:])
        return QuizSession(
            id=session["id"], deck=DeckReference(id=deck.id, name=deck.name),
            total_questions=len(order), current_index=session["current_index"],
            card=current, complete=bool(session["completed"]), requeued=requeued,
        )
