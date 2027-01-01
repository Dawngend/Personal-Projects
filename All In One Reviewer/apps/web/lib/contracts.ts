import { z } from "zod";

/** Hand-written client contract verified by Phase 2's FastAPI OpenAPI test. */
export const QuestionStyleSchema = z.enum(["multiple_choice", "enumeration", "problem", "mixed"]);
export type QuestionStyle = z.infer<typeof QuestionStyleSchema>;

export const ModuleSchema = z.object({
  id: z.string().startsWith("mod_"),
  filename: z.string(),
  mediaType: z.string(),
  sizeBytes: z.number().int().nonnegative(),
  contentHash: z.string().startsWith("sha256:"),
  extractionStatus: z.enum(["pending", "ready", "failed"]),
  duplicate: z.boolean().default(false),
});
export type ModuleItem = z.infer<typeof ModuleSchema>;

export const ModuleRefSchema = z.object({
  id: z.string().startsWith("mod_"),
  filename: z.string(),
});
export type ModuleRef = z.infer<typeof ModuleRefSchema>;

export const DeckProgressSchema = z.object({
  new: z.number().int(),
  learning: z.number().int(),
  mastered: z.number().int(),
  due: z.number().int(),
});
export type DeckProgress = z.infer<typeof DeckProgressSchema>;

export const DeckSchema = z.object({
  id: z.number().int(),
  name: z.string(),
  subject: z.string(),
  modules: z.array(z.string()),
  // Absent for decks generated before the Reviewer view shipped, or via the
  // legacy Streamlit path -- those fall back to the plain `modules` names.
  moduleRefs: z.array(ModuleRefSchema).nullable().optional(),
  cardCount: z.number().int(),
  questionTypes: z.record(z.string(), z.number().int()),
  totalMisses: z.number().int(),
  // Absent when talking to an API older than the Leitner-box release.
  progress: DeckProgressSchema.optional(),
});
export type DeckSummary = z.infer<typeof DeckSchema>;

export const GenerationJobSchema = z.object({
  id: z.string().startsWith("gen_"),
  status: z.enum(["queued", "running", "complete", "failed"]),
  stage: z.enum([
    "queued",
    "extracting",
    "retrieving_memory",
    "generating",
    "validating",
    "saving",
    "complete",
    "failed",
  ]),
  progress: z.number().min(0).max(100),
  message: z.string().nullable().optional(),
  cardsReceived: z.number().int(),
  cardsValid: z.number().int(),
  deckId: z.number().int().nullable().optional(),
  error: z.string().nullable().optional(),
});
export type GenerationJob = z.infer<typeof GenerationJobSchema>;

export const NoteDepthSchema = z.enum(["summary", "standard", "deep"]);
export type NoteDepth = z.infer<typeof NoteDepthSchema>;

export const NoteRequestSchema = z.object({
  title: z.string().trim().min(2, "Name the notes."),
  subject: z.string().trim().min(2, "Add a subject."),
  moduleIds: z.array(z.string().startsWith("mod_")).min(1, "Choose at least one module."),
  depth: NoteDepthSchema,
  includeSubjectMemory: z.boolean(),
});
export type NoteRequest = z.infer<typeof NoteRequestSchema>;

export const NoteJobSchema = z.object({
  id: z.string().startsWith("notejob_"),
  status: z.enum(["queued", "running", "complete", "failed"]),
  stage: z.enum([
    "queued",
    "extracting",
    "retrieving_memory",
    "generating",
    "validating",
    "saving",
    "complete",
    "failed",
  ]),
  progress: z.number().min(0).max(100),
  message: z.string().nullable().optional(),
  sectionsReceived: z.number().int(),
  sectionsValid: z.number().int(),
  noteId: z.number().int().nullable().optional(),
  error: z.string().nullable().optional(),
});
export type NoteJob = z.infer<typeof NoteJobSchema>;

const SearchResultSchema = z
  .object({
    id: z.number().int(),
    title: z.string(),
    subject: z.string(),
    snippet: z.string(),
  })
  .strict();

export const SearchResultsSchema = z.object({
  notes: z.array(SearchResultSchema),
  cards: z.array(SearchResultSchema.extend({ deckId: z.number().int() })),
});
export type SearchResult = z.infer<typeof SearchResultSchema>;

const KeyTermSchema = z.object({ term: z.string(), definition: z.string() }).strict();
const NotePropertySchema = z.object({ name: z.string(), statement: z.string() }).strict();
const WorkedExampleSchema = z
  .object({ problem: z.string(), steps: z.array(z.string()), answer: z.string() })
  .strict();
const MemoryAidSchema = z.object({ label: z.string(), text: z.string() }).strict();
const ComparisonSchema = z
  .object({ title: z.string(), columns: z.array(z.string()), rows: z.array(z.array(z.string())) })
  .strict();
const CramItemSchema = z.object({ topic: z.string(), remember: z.string() }).strict();
const NoteSectionSchema = z
  .object({
    heading: z.string(),
    summary: z.string(),
    keyTerms: z.array(KeyTermSchema),
    properties: z.array(NotePropertySchema),
    workedExamples: z.array(WorkedExampleSchema),
    commonMistakes: z.array(z.string()),
    sourceRefs: z.array(z.string()),
    // Defaults keep a response from an API that predates reviewer-style notes parseable.
    memoryAids: z.array(MemoryAidSchema).default([]),
    comparisons: z.array(ComparisonSchema).default([]),
  })
  .strict();
const FormulaSchema = z
  .object({ name: z.string(), expression: z.string(), whenToUse: z.string() })
  .strict();
const SelfCheckSchema = z.object({ question: z.string(), answer: z.string() }).strict();

export const NoteContentSchema = z
  .object({
    sections: z.array(NoteSectionSchema),
    formulaSheet: z.array(FormulaSchema),
    selfCheck: z.array(SelfCheckSchema),
    cramSheet: z.array(CramItemSchema).default([]),
  })
  .strict();
export type NoteContent = z.infer<typeof NoteContentSchema>;

export const NoteSummarySchema = z
  .object({
    id: z.number().int(),
    title: z.string(),
    subject: z.string(),
    moduleIds: z.array(z.string()),
    createdAt: z.string(),
    updatedAt: z.string(),
  })
  .strict();
export type NoteSummary = z.infer<typeof NoteSummarySchema>;

export const NoteDetailSchema = NoteSummarySchema.extend({ content: NoteContentSchema });
export type NoteDetail = z.infer<typeof NoteDetailSchema>;

const MultipleChoiceCard = z
  .object({
    id: z.number(),
    type: z.literal("multiple_choice"),
    question: z.string(),
    options: z.array(z.string()),
  })
  .strict();
const EnumerationCard = z
  .object({
    id: z.number(),
    type: z.literal("enumeration"),
    question: z.string(),
    expectedCount: z.number().int(),
  })
  .strict();
const ProblemCard = z
  .object({
    id: z.number(),
    type: z.literal("problem"),
    question: z.string(),
    answerFormatHint: z.string().nullable().optional(),
  })
  .strict();
export const QuizCardSchema = z.discriminatedUnion("type", [
  MultipleChoiceCard,
  EnumerationCard,
  ProblemCard,
]);
export type QuizCard = z.infer<typeof QuizCardSchema>;

export const DeckDetailSchema = DeckSchema.extend({
  cards: z.array(QuizCardSchema).nullable().optional(),
});
export type DeckDetail = z.infer<typeof DeckDetailSchema>;

export type SessionMode = "all" | "missed" | "due" | "new";

export const QuizSessionSchema = z
  .object({
    id: z.string().startsWith("quiz_"),
    deck: z.object({ id: z.number().int(), name: z.string() }),
    totalQuestions: z.number().int().nonnegative(),
    currentIndex: z.number().int().nonnegative(),
    card: QuizCardSchema.nullable(),
    complete: z.boolean(),
    // Cards waiting to come back after a first-try miss. Absent on older APIs.
    requeued: z.number().int().nonnegative().optional(),
  })
  .strict();
export type QuizSession = z.infer<typeof QuizSessionSchema>;

/** Answer-key fields exist only in post-grade or explicit reveal responses. */
export const GradeResultSchema = z
  .object({
    correct: z.boolean(),
    complete: z.boolean(),
    feedback: z.string(),
    caughtItems: z.array(z.string()).nullable().optional(),
    missedItems: z.array(z.string()).nullable().optional(),
    expectedAnswer: z.string().nullable().optional(),
    solutionSteps: z.array(z.string()).nullable().optional(),
    /**
     * Which comparison tier proved a problem answer equivalent, so a verbatim
     * match reads differently from an accepted equivalent form. Absent or null
     * whenever the ladder did not run or did not match; the internal "fail"
     * outcome is never sent to the client.
     */
    matchedTier: z.enum(["exact", "numeric", "structured", "symbolic"]).nullable().optional(),
  })
  .strict();
export type GradeResult = z.infer<typeof GradeResultSchema>;
export type MatchedTier = NonNullable<GradeResult["matchedTier"]>;

export const RevealResultSchema = z
  .object({ expectedAnswer: z.string(), solutionSteps: z.array(z.string()) })
  .strict();
export type RevealResult = z.infer<typeof RevealResultSchema>;

export const SessionSummarySchema = z
  .object({
    totalQuestions: z.number().int().nonnegative(),
    attempted: z.number().int().nonnegative(),
    correct: z.number().int().nonnegative(),
    uniqueCards: z.number().int().nonnegative().optional(),
    firstTryCorrect: z.number().int().nonnegative().optional(),
    missedCardIds: z.array(z.number().int()),
    revealedCardIds: z.array(z.number().int()),
    // Absent on older APIs, which only send the ids above.
    missedCards: z.array(z.object({ id: z.number().int(), prompt: z.string() })).optional(),
    complete: z.boolean(),
  })
  .strict();
export type SessionSummary = z.infer<typeof SessionSummarySchema>;

export const TodaySchema = z.object({
  date: z.string(),
  dueCount: z.number().int(),
  decks: z.array(
    z.object({
      deckId: z.number().int(),
      name: z.string(),
      subject: z.string(),
      due: z.number().int(),
      sessionSize: z.number().int(),
      catchUpDays: z.number().int(),
    }),
  ),
});
export type Today = z.infer<typeof TodaySchema>;

export const ChatActionSchema = z.enum(["explain", "summarize", "fill_gaps"]);
export type ChatAction = z.infer<typeof ChatActionSchema>;

export const ChatMessageSchema = z
  .object({
    id: z.string().startsWith("msg_"),
    role: z.enum(["user", "assistant"]),
    content: z.string(),
    createdAt: z.string(),
  })
  .strict();
export type ChatMessage = z.infer<typeof ChatMessageSchema>;

export const GenerationRequestSchema = z.object({
  deckName: z.string().trim().min(2, "Name the deck."),
  subject: z.string().trim().min(2, "Add a subject."),
  moduleIds: z.array(z.string().startsWith("mod_")).min(1, "Choose at least one module."),
  questionStyle: QuestionStyleSchema,
  totalQuestions: z.number().int().min(1).max(100),
  includeSubjectMemory: z.boolean(),
});
export type GenerationRequest = z.infer<typeof GenerationRequestSchema>;
