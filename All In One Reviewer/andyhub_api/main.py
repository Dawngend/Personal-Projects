"""Versioned FastAPI application for the AndyHub Phase 2 parity surface."""

from __future__ import annotations

from contextlib import asynccontextmanager
import hashlib
import hmac
import json
import logging
import os
from pathlib import Path
import threading
import time
from typing import AsyncIterator, Callable
from uuid import uuid4

from fastapi import FastAPI, File, Header, HTTPException, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse

from generator import GenerationDependencies, default_generation_dependencies
from rag_engine import initialize_course_memory

from .persistence import ApiRepository
from .schemas import (
    ChatMessage,
    ChatRequest,
    ClassCodeRequest,
    DeckDetail,
    DeckSummary,
    GenerationJob,
    GenerationRequest,
    GradeResult,
    ModuleItem,
    ModuleList,
    NoteDetail,
    NoteJob,
    NoteRequest,
    NoteSummary,
    QuizSession,
    QuizSessionRequest,
    RevealResult,
    SearchResults,
    SessionSummary,
    SubmitAnswer,
    TodayReview,
)
from .search import search
from .services import ALLOWED_UPLOADS, ChatService, DeckService, GenerationService, ModuleService, NoteService, QuizService
from .settings import Settings
from .structured_logging import configure_logging, log_event


LOGGER = logging.getLogger("andyhub.api")
CLASS_CODE_COOKIE_NAME = "andyhub_class"
CLASS_CODE_COOKIE_PATH = "/api/v1/modules"
CLASS_CODE_COOKIE_MAX_AGE = 180 * 24 * 60 * 60
_CLASS_CODE_HMAC_MESSAGE = b"andyhub-class-code-v1"


def create_app(
    settings: Settings | None = None,
    *,
    dependencies_factory: Callable[[], GenerationDependencies] = default_generation_dependencies,
    chat_clock: Callable[[], float] = time.monotonic,
) -> FastAPI:
    configure_logging()
    settings = settings or Settings.defaults()
    repository = ApiRepository(settings.database_path)
    module_service = ModuleService(settings, repository)
    deck_service = DeckService(settings.database_path, module_lookup=repository.get_module)
    worker_lock = threading.Lock()
    generation_service = GenerationService(settings, repository, dependencies_factory, worker_lock)
    note_service = NoteService(settings, repository, dependencies_factory, worker_lock)
    quiz_service = QuizService(repository, settings.database_path)
    chat_service = ChatService(settings, repository, module_service, clock=chat_clock)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.course_memory_status = "ok"
        if settings.initialize_course_memory:
            try:
                initialize_course_memory(settings.resolved_course_memory_directory)
            except Exception:
                app.state.course_memory_status = "unavailable"
        if settings.start_generation_worker:
            generation_service.start()
            note_service.start()
        try:
            yield
        finally:
            if settings.start_generation_worker:
                generation_service.stop()
                note_service.stop()

    production = settings.environment == "production"
    app = FastAPI(
        title="AndyHub API",
        version="1.0.0",
        lifespan=lifespan,
        docs_url=None if production else "/docs",
        redoc_url=None if production else "/redoc",
        openapi_url=None if production else "/openapi.json",
    )
    app.state.settings = settings
    app.state.generation_service = generation_service
    app.state.note_service = note_service

    @app.middleware("http")
    async def structured_request_log(request: Request, call_next):
        request_id = request.headers.get("x-request-id") or uuid4().hex
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception as exc:
            log_event(
                LOGGER,
                "http_request_failed",
                request_id=request_id,
                method=request.method,
                path=request.url.path,
                status=500,
                duration_ms=round((time.perf_counter() - started) * 1000, 2),
                error_code=type(exc).__name__,
            )
            raise
        response.headers["x-request-id"] = request_id
        log_event(
            LOGGER,
            "http_request_completed",
            request_id=request_id,
            method=request.method,
            path=request.url.path,
            status=response.status_code,
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
        )
        return response

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException) -> JSONResponse:
        detail = exc.detail if isinstance(exc.detail, dict) else {"code": "request_error", "message": str(exc.detail)}
        return JSONResponse(status_code=exc.status_code, content={"error": detail})

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"error": {"code": "validation_error", "message": "Request validation failed", "details": exc.errors()}})

    @app.get("/api/v1/health")
    def health() -> JSONResponse:
        database_status = "ok" if repository.ping() else "unavailable"
        course_memory_status = getattr(app.state, "course_memory_status", "ok")
        generator_status = "configured" if _groq_is_configured() else "unconfigured"
        status = (
            "ok"
            if database_status == "ok"
            and course_memory_status == "ok"
            and generator_status == "configured"
            else "degraded"
        )
        return JSONResponse(
            status_code=200 if status == "ok" else 503,
            content={
                "status": status,
                "service": "api",
                "database": database_status,
                "course_memory": course_memory_status,
                "generator": generator_status,
                "worker_mode": "embedded" if settings.start_generation_worker else "external",
            },
        )

    @app.get("/api/v1/capabilities")
    def capabilities() -> dict[str, object]:
        return {"file_types": list(ALLOWED_UPLOADS.values()), "max_upload_bytes": settings.max_upload_bytes, "question_styles": ["multiple_choice", "enumeration", "problem", "mixed"], "note_depths": ["summary", "standard", "deep"], "features": {"sse_generation_progress": True, "generated_notes": True, "durable_quiz_sessions": True}}

    @app.get("/api/v1/review/today", response_model=TodayReview)
    def today_review() -> TodayReview:
        return deck_service.today()

    @app.get("/api/v1/modules", response_model=ModuleList)
    def list_modules() -> ModuleList:
        return ModuleList(items=module_service.list())

    @app.post("/api/v1/modules", status_code=201, response_model=ModuleList)
    async def upload_modules(files: list[UploadFile] = File(...)) -> ModuleList:
        if not files:
            raise HTTPException(status_code=422, detail={"code": "no_files", "message": "At least one file is required"})
        return ModuleList(items=[await module_service.store(upload) for upload in files])

    @app.post("/api/v1/class-code", status_code=204)
    def submit_class_code(request: ClassCodeRequest) -> Response:
        if not _normalize_class_code(settings.class_code):
            return Response(status_code=204)
        if not _has_valid_class_code(request.code, settings.class_code):
            raise HTTPException(
                status_code=403,
                detail={"code": "wrong_class_code", "message": "That code is not right."},
            )
        response = Response(status_code=204)
        response.set_cookie(
            key=CLASS_CODE_COOKIE_NAME,
            value=_class_code_token(settings.class_code),
            max_age=CLASS_CODE_COOKIE_MAX_AGE,
            path=CLASS_CODE_COOKIE_PATH,
            httponly=True,
            secure=production,
            samesite="lax",
        )
        return response

    @app.get("/api/v1/modules/{module_id}/file")
    def get_module_file(module_id: str, request: Request) -> FileResponse:
        if not _has_valid_class_cookie(request.cookies.get(CLASS_CODE_COOKIE_NAME), settings.class_code):
            raise HTTPException(
                status_code=401,
                detail={"code": "class_code_required", "message": "Enter your class code to open this file."},
            )
        module, path = module_service.resolve_file(module_id)
        return FileResponse(path, media_type=module.media_type, filename=module.filename)

    @app.get("/api/v1/modules/{module_id}/chat", response_model=list[ChatMessage])
    def get_module_chat(module_id: str) -> list[ChatMessage]:
        return chat_service.history(module_id)

    @app.post("/api/v1/modules/{module_id}/chat/events")
    async def post_module_chat(module_id: str, request: ChatRequest) -> StreamingResponse:
        module_service.resolve_file(module_id)
        chat_service.check_rate_limit()

        def stream():
            for delta in chat_service.stream_reply(module_id, request.message, request.action):
                yield f"event: token\ndata: {json.dumps({'delta': delta})}\n\n"
            yield "event: done\ndata: {}\n\n"

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

    @app.get("/api/v1/decks", response_model=list[DeckSummary])
    def list_decks(subject: str | None = None, search: str | None = None, limit: int = Query(default=50, ge=1, le=100)) -> list[DeckSummary]:
        return deck_service.list(subject, search, limit)

    @app.get("/api/v1/decks/{deck_id}", response_model=DeckDetail)
    def get_deck(deck_id: int, include: str | None = None) -> DeckDetail:
        return deck_service.get(deck_id, include_cards=include == "cards")

    @app.post("/api/v1/generation-jobs", status_code=202, response_model=GenerationJob)
    def create_generation_job(request: GenerationRequest) -> GenerationJob:
        return generation_service.submit(request)

    @app.get("/api/v1/generation-jobs/{job_id}", response_model=GenerationJob)
    def get_generation_job(job_id: str) -> GenerationJob:
        return generation_service.job(job_id)

    @app.get("/api/v1/generation-jobs/{job_id}/events")
    async def generation_events(job_id: str) -> StreamingResponse:
        generation_service.job(job_id)

        async def stream() -> AsyncIterator[str]:
            last = None
            while True:
                job = generation_service.job(job_id).model_dump(mode="json", by_alias=True)
                payload = json.dumps(job, separators=(",", ":"))
                if payload != last:
                    yield f"event: progress\ndata: {payload}\n\n"
                    last = payload
                if job["status"] in {"complete", "failed"}:
                    break
                import asyncio
                await asyncio.sleep(0.5)

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

    @app.post("/api/v1/note-jobs", status_code=202, response_model=NoteJob)
    def create_note_job(request: NoteRequest) -> NoteJob:
        return note_service.submit(request)

    @app.get("/api/v1/note-jobs/{job_id}", response_model=NoteJob)
    def get_note_job(job_id: str) -> NoteJob:
        return note_service.job(job_id)

    @app.get("/api/v1/note-jobs/{job_id}/events")
    async def note_events(job_id: str) -> StreamingResponse:
        note_service.job(job_id)

        async def stream() -> AsyncIterator[str]:
            last = None
            while True:
                job = note_service.job(job_id).model_dump(mode="json", by_alias=True)
                payload = json.dumps(job, separators=(",", ":"))
                if payload != last:
                    yield f"event: progress\ndata: {payload}\n\n"
                    last = payload
                if job["status"] in {"complete", "failed"}:
                    break
                import asyncio
                await asyncio.sleep(0.5)

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

    @app.get("/api/v1/search", response_model=SearchResults)
    def search_notes_and_cards(q: str = "") -> SearchResults:
        return search(settings.database_path, q)

    @app.get("/api/v1/notes", response_model=list[NoteSummary])
    def list_notes() -> list[NoteSummary]:
        return note_service.list()

    @app.get("/api/v1/notes/{note_id}", response_model=NoteDetail)
    def get_note(note_id: int) -> NoteDetail:
        return note_service.get(note_id)

    @app.delete("/api/v1/notes/{note_id}", status_code=204)
    def delete_note(
        note_id: int,
        x_andyhub_owner_key: str | None = Header(default=None, alias="X-AndyHub-Owner-Key"),
    ) -> Response:
        if not _has_valid_owner_key(x_andyhub_owner_key, settings.owner_key):
            raise HTTPException(
                status_code=403,
                detail={"code": "forbidden", "message": "Only the owner can delete notes."},
            )
        note_service.delete(note_id)
        return Response(status_code=204)

    @app.post("/api/v1/quiz-sessions", response_model=QuizSession)
    def create_quiz_session(request: QuizSessionRequest) -> QuizSession:
        return quiz_service.create(request.deck_id, request.mode, request.from_session_id)

    @app.get("/api/v1/quiz-sessions/{session_id}", response_model=QuizSession)
    def get_quiz_session(session_id: str) -> QuizSession:
        return quiz_service.get(session_id)

    @app.post("/api/v1/quiz-sessions/{session_id}/answers", response_model=GradeResult)
    def submit_answer(session_id: str, request: SubmitAnswer) -> GradeResult:
        return quiz_service.grade(session_id, request.card_id, request.answer.type, request.answer.value)

    @app.post("/api/v1/quiz-sessions/{session_id}/cards/{card_id}/reveal-solution", response_model=RevealResult)
    def reveal_solution(session_id: str, card_id: int) -> RevealResult:
        return quiz_service.reveal(session_id, card_id)

    @app.post("/api/v1/quiz-sessions/{session_id}/advance", response_model=QuizSession)
    def advance_session(session_id: str) -> QuizSession:
        return quiz_service.advance(session_id)

    @app.get("/api/v1/quiz-sessions/{session_id}/summary", response_model=SessionSummary)
    def session_summary(session_id: str) -> SessionSummary:
        return quiz_service.summary(session_id)

    return app


def _has_valid_owner_key(provided: str | None, expected: str) -> bool:
    if not expected or provided is None:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))


def _normalize_class_code(value: str) -> str:
    return value.strip().casefold()


def _class_code_token(class_code: str) -> str:
    # HMAC keyed by the class code invalidates existing cookies when the setting rotates.
    key = _normalize_class_code(class_code).encode("utf-8")
    return hmac.new(key, _CLASS_CODE_HMAC_MESSAGE, hashlib.sha256).hexdigest()


def _has_valid_class_code(provided: str, expected: str) -> bool:
    return hmac.compare_digest(
        _normalize_class_code(provided).encode("utf-8"),
        _normalize_class_code(expected).encode("utf-8"),
    )


def _has_valid_class_cookie(cookie: str | None, class_code: str) -> bool:
    expected = _normalize_class_code(class_code)
    if not expected:
        return True
    if not cookie:
        return False
    return hmac.compare_digest(
        cookie.encode("utf-8"),
        _class_code_token(expected).encode("utf-8"),
    )


def _groq_is_configured() -> bool:
    if os.environ.get("GROQ_API_KEY", "").strip():
        return True
    secret_file = os.environ.get("GROQ_API_KEY_FILE", "").strip()
    if secret_file:
        try:
            return bool(Path(secret_file).read_text(encoding="utf-8").strip())
        except OSError:
            return False
    return False


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(create_app(), host="127.0.0.1", port=8000)
