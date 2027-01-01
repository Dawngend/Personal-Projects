// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { NoteWorkshop } from "../components/notes/note-workshop";
import { api, subscribeToNoteGeneration } from "../lib/api";
import type { ModuleItem, NoteJob } from "../lib/contracts";

vi.mock("@/lib/api", () => ({
  api: { listModules: vi.fn(), startNoteGeneration: vi.fn(), getNoteGeneration: vi.fn() },
  subscribeToNoteGeneration: vi.fn(),
}));

const mockedApi = vi.mocked(api);
const queuedJob: NoteJob = {
  id: "notejob_1",
  status: "queued",
  stage: "queued",
  progress: 0,
  message: null,
  sectionsReceived: 0,
  sectionsValid: 0,
  noteId: null,
  error: null,
};
const weekOne: ModuleItem = {
  id: "mod_1",
  filename: "week1.pdf",
  mediaType: "application/pdf",
  sizeBytes: 2048,
  contentHash: "sha256:mod_1",
  extractionStatus: "ready",
  duplicate: false,
};

describe("NoteWorkshop earlier files", () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(async () => {
    vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
    vi.clearAllMocks();
    vi.mocked(subscribeToNoteGeneration).mockReturnValue(vi.fn());
    mockedApi.listModules.mockResolvedValue([weekOne]);
    mockedApi.startNoteGeneration.mockResolvedValue(queuedJob);
    container = document.body.appendChild(document.createElement("div"));
    root = createRoot(container);
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    await act(async () => {
      root.render(
        <QueryClientProvider client={queryClient}>
          <NoteWorkshop initialModuleIds={["mod_1"]} initialSubject="Math" initialTitle="Finals" />
        </QueryClientProvider>,
      );
    });
    await vi.waitFor(() => expect(container.textContent).toContain("week1.pdf"));
  });

  afterEach(async () => {
    await act(async () => root.unmount());
    container.remove();
    vi.unstubAllGlobals();
  });

  async function generate(tickBox: boolean) {
    const earlierFiles = container.querySelector<HTMLInputElement>(
      'input[name="includeSubjectMemory"]',
    )!;
    expect(earlierFiles.checked).toBe(false);
    if (tickBox) await act(async () => earlierFiles.click());
    await act(async () => {
      container.querySelector("form")!.requestSubmit();
    });
    await vi.waitFor(() => expect(mockedApi.startNoteGeneration).toHaveBeenCalledTimes(1));
    return mockedApi.startNoteGeneration.mock.calls[0]?.[0];
  }

  it("is unchecked at first and sends false", async () => {
    expect(await generate(false)).toMatchObject({ includeSubjectMemory: false });
  });

  it("sends true once the box is ticked", async () => {
    expect(await generate(true)).toMatchObject({ includeSubjectMemory: true });
  });

  it("explains the choice in plain words", () => {
    expect(container.textContent).toContain("Also use earlier files from this subject");
    expect(container.textContent).not.toContain("scopes retrieval");
  });
});
