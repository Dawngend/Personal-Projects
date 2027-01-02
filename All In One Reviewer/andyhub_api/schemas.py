"""OpenAPI models. Safe quiz cards intentionally contain no answer key."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


QuestionStyle = Literal["multiple_choice", "enumeration", "problem", "mixed"]
NoteDepth = Literal["summary", "standard", "deep"]


def _camel_case(value: str) -> str:
    head, *tail = value.split("_")
    return head + "".join(part.title() for part in tail)


class ApiModel(BaseModel):
    model_config = ConfigDict(alias_generator=_camel_case, populate_by_name=True)


class MultipleChoiceCard(ApiModel):
    id: int
    type: Literal["multiple_choice"]
    question: str
    options: list[str]


class EnumerationCard(ApiModel):
    id: int
    type: Literal["enumeration"]
    question: str
    expected_count: int


class ProblemCard(ApiModel):
    id: int
    type: Literal["problem"]
    question: str
    answer_format_hint: str | None = None


QuizCard = Annotated[
    MultipleChoiceCard | EnumerationCard | ProblemCard,
    Field(discriminator="type"),
]


class ModuleRef(ApiModel):
    id: str
    filename: str


class DeckProgress(ApiModel):
    """Box counts: new 0, learning 1–3, mastered 4–5; due is a separate subset."""

    new: int
    learning: int
    mastered: int
    due: int


class DeckSummary(ApiModel):
    id: int
    name: str
    subject: str
    modules: list[str]
    # None for decks generated before the Reviewer view shipped, or via the
    # legacy Streamlit path, which never has module ids to offer. `modules`
    # above stays the display-name list for those; this is additive.
    module_refs: list[ModuleRef] | None = None
    card_count: int
    question_types: dict[str, int]
    total_misses: int = Field(description="Number of cards whose latest study result was wrong.")
    progress: DeckProgress


class DeckDetail(DeckSummary):
    cards: list[QuizCard] | None = None


class TodayDeck(ApiModel):
    deck_id: int
    name: str
    subject: str
    due: int
    session_size: int
    catch_up_days: int


class TodayReview(ApiModel):
    """Scheduled reviews for an ISO Manila date, ordered by descending due count."""

    date: str
    due_count: int
    decks: list[TodayDeck]


class ModuleItem(ApiModel):
    id: str
    filename: str
    media_type: str
    size_bytes: int
    content_hash: str
    extraction_status: Literal["pending", "ready", "failed"]
    duplicate: bool = False


class ModuleList(ApiModel):
    items: list[ModuleItem]


class GenerationRequest(ApiModel):
    deck_name: str = Field(min_length=1, max_length=200)
    subject: str = Field(min_length=1, max_length=200)
    module_ids: list[str] = Field(min_length=1, max_length=20)
    question_style: QuestionStyle = "mixed"
    total_questions: int = Field(ge=1, le=100)
    include_subject_memory: bool = False


class GenerationJob(ApiModel):
    id: str
    status: Literal["queued", "running", "complete", "failed"]
    stage: Literal["queued", "extracting", "retrieving_memory", "generating", "validating", "saving", "complete", "failed"]
    progress: int = Field(ge=0, le=100)
    message: str | None = None
    cards_received: int = 0
    cards_valid: int = 0
    deck_id: int | None = None
    error: str | None = None


class NoteRequest(ApiModel):
    title: str = Field(min_length=1, max_length=200)
    subject: str = Field(min_length=1, max_length=200)
    module_ids: list[str] = Field(min_length=1, max_length=20)
    depth: NoteDepth = "standard"
    include_subject_memory: bool = False


class NoteJob(ApiModel):
    id: str
    status: Literal["queued", "running", "complete", "failed"]
    stage: Literal["queued", "extracting", "retrieving_memory", "generating", "validating", "saving", "complete", "failed"]
    progress: int = Field(ge=0, le=100)
    message: str | None = None
    sections_received: int = 0
    sections_valid: int = 0
    note_id: int | None = None
    error: str | None = None


class KeyTerm(ApiModel):
    term: str = Field(min_length=1)
    definition: str = Field(min_length=1)


class NoteProperty(ApiModel):
    name: str = Field(min_length=1)
    statement: str = Field(min_length=1)


class WorkedExample(ApiModel):
    problem: str = Field(min_length=1)
    steps: list[str] = Field(min_length=1)
    answer: str = Field(min_length=1)


class MemoryAid(ApiModel):
    """A mnemonic or chunking trick for one acronym, list, or number set. Written by Andy, not the source."""

    label: str = Field(min_length=1)
    text: str = Field(min_length=1)


class Comparison(ApiModel):
    """A side-by-side table for concepts students confuse (for example 401 vs 403)."""

    title: str = Field(min_length=1)
    columns: list[str] = Field(min_length=2)
    rows: list[list[str]] = Field(min_length=1)

    @model_validator(mode="after")
    def _rows_match_columns(self) -> "Comparison":
        if any(len(row) != len(self.columns) for row in self.rows):
            raise ValueError("every comparison row must have one cell per column")
        return self


class CramItem(ApiModel):
    topic: str = Field(min_length=1)
    remember: str = Field(min_length=1)


class NoteSection(ApiModel):
    heading: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    key_terms: list[KeyTerm]
    properties: list[NoteProperty]
    worked_examples: list[WorkedExample]
    common_mistakes: list[str]
    source_refs: list[str]
    # Added for reviewer-style notes; defaults keep every previously stored note valid.
    memory_aids: list[MemoryAid] = Field(default_factory=list)
    comparisons: list[Comparison] = Field(default_factory=list)


class Formula(ApiModel):
    name: str = Field(min_length=1)
    expression: str = Field(min_length=1)
    when_to_use: str = Field(min_length=1)


class SelfCheck(ApiModel):
    question: str = Field(min_length=1)
    answer: str = Field(min_length=1)


class NoteContent(ApiModel):
    sections: list[NoteSection] = Field(min_length=1)
    formula_sheet: list[Formula]
    self_check: list[SelfCheck]
    cram_sheet: list[CramItem] = Field(default_factory=list)


class NoteSummary(ApiModel):
    id: int
    title: str
    subject: str
    module_ids: list[str]
    created_at: str
    updated_at: str


class NoteDetail(NoteSummary):
    content: NoteContent


class SearchResult(ApiModel):
    id: int
    title: str
    subject: str
    snippet: str


class CardSearchResult(SearchResult):
    deck_id: int


class SearchResults(ApiModel):
    notes: list[SearchResult]
    cards: list[CardSearchResult]


class QuizSessionRequest(ApiModel):
    deck_id: int
    mode: Literal["all", "missed", "due", "new"] = Field(
        default="all",
        description="Missed selects the source session's misses or defaults to latest wrong results; "
        "due selects scheduled cards due today; new selects cards in box 0.",
    )
    from_session_id: str | None = None


class DeckReference(ApiModel):
    id: int
    name: str


class QuizSession(ApiModel):
    id: str
    deck: DeckReference
    total_questions: int
    current_index: int
    card: QuizCard | None
    complete: bool
    requeued: int = Field(description="Return passes still waiting in the queue, excluding the current card.")


class MultipleChoiceAnswer(ApiModel):
    type: Literal["multiple_choice"]
    value: str = Field(max_length=2000)


class EnumerationAnswer(ApiModel):
    type: Literal["enumeration"]
    value: str = Field(max_length=2000)


class ProblemAnswer(ApiModel):
    type: Literal["problem"]
    value: str = Field(max_length=2000)


AnswerPayload = Annotated[
    MultipleChoiceAnswer | EnumerationAnswer | ProblemAnswer,
    Field(discriminator="type"),
]


class SubmitAnswer(ApiModel):
    card_id: int
    answer: AnswerPayload


class GradeResult(ApiModel):
    correct: bool
    complete: bool
    feedback: str
    caught_items: list[str] | None = None
    missed_items: list[str] | None = None
    expected_answer: str | None = None
    solution_steps: list[str] | None = None
    # Which comparison tier proved a problem answer equivalent, letting the UI
    # separate a verbatim match from an accepted equivalent form. None whenever
    # the ladder did not run (multiple choice, enumeration) or did not match.
    matched_tier: Literal["exact", "numeric", "structured", "symbolic"] | None = None


class RevealResult(ApiModel):
    expected_answer: str
    solution_steps: list[str]


ChatAction = Literal["explain", "summarize", "fill_gaps"]


class ChatMessage(ApiModel):
    id: str
    role: Literal["user", "assistant"]
    content: str
    created_at: str


class ChatRequest(ApiModel):
    message: str = Field(min_length=1, max_length=4000)
    action: ChatAction | None = None


class ClassCodeRequest(ApiModel):
    code: str


class MissedCard(ApiModel):
    id: int
    prompt: str


class SessionSummary(ApiModel):
    total_questions: int
    attempted: int
    correct: int
    unique_cards: int
    first_try_correct: int
    missed_card_ids: list[int]
    revealed_card_ids: list[int]
    complete: bool
    missed_cards: list[MissedCard]
