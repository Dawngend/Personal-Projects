// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DeckWorkshop } from "../components/deck/deck-workshop";
import { api, subscribeToGeneration } from "../lib/api";
import type { GenerationJob, ModuleItem } from "../lib/contracts";

vi.mock("@/lib/api", () => ({
  api: {
    listModules: vi.fn(),
    uploadModules: vi.fn(),
    startGeneration: vi.fn(),
    getGeneration: vi.fn(),
  },
  subscribeToGeneration: vi.fn(),
}));

const mockedApi = vi.mocked(api);
const mockedSubscribe = vi.mocked(subscribeToGeneration);

function createDeferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function makeModule(id: string, filename: string): ModuleItem {
  return {
    id,
    filename,
    mediaType: "application/pdf",
    sizeBytes: 2048,
    contentHash: `sha256:${id}`,
    extractionStatus: "ready",
    duplicate: false,
  };
}

function makeJob(
  status: GenerationJob["status"],
  overrides: Partial<GenerationJob> = {},
): GenerationJob {
  const stage: GenerationJob["stage"] =
    status === "queued"
      ? "queued"
      : status === "running"
        ? "generating"
        : status === "complete"
          ? "complete"
          : "failed";
  return {
    id: "gen_1",
    status,
    stage,
    progress: status === "complete" ? 100 : status === "running" ? 50 : 0,
    message: null,
    cardsReceived: 0,
    cardsValid: 0,
    deckId: status === "complete" ? 12 : null,
    error: status === "failed" ? "Worker failed" : null,
    ...overrides,
  };
}

function setInputValue(input: HTMLInputElement, value: string) {
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
  setter.call(input, value);
  input.dispatchEvent(new Event("input", { bubbles: true }));
  input.dispatchEvent(new Event("change", { bubbles: true }));
}

async function flush() {
  await act(async () => {
    await Promise.resolve();
  });
}

async function submitForm(container: HTMLElement) {
  const form = container.querySelector<HTMLFormElement>("form")!;
  const button = form.querySelector<HTMLButtonElement>('button[type="submit"]')!;
  await act(async () => {
    button.click();
    if (button.disabled) {
      form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    }
    await Promise.resolve();
  });
}

describe("DeckWorkshop", () => {
  let container: HTMLDivElement;
  let root: Root;
  let queryClient: QueryClient;
  let onJobUpdate: ((job: GenerationJob) => void) | null;

  beforeEach(() => {
    vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
    vi.clearAllMocks();
    onJobUpdate = null;
    mockedSubscribe.mockImplementation((_jobId, onJob) => {
      onJobUpdate = onJob;
      return vi.fn();
    });
    container = document.body.appendChild(document.createElement("div"));
    root = createRoot(container);
    queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });
  });

  afterEach(async () => {
    await act(async () => root.unmount());
    queryClient.clear();
    container.remove();
    vi.unstubAllGlobals();
  });

  async function renderWorkshop(initialModules: ModuleItem[]) {
    mockedApi.listModules.mockResolvedValue(initialModules);
    await act(async () => {
      root.render(
        <QueryClientProvider client={queryClient}>
          <DeckWorkshop />
        </QueryClientProvider>,
      );
    });
    await vi.waitFor(async () => {
      await flush();
      expect(
        container.querySelectorAll('input[type="checkbox"]:not([name="includeSubjectMemory"])')
          .length,
      ).toBe(initialModules.length);
    });
  }

  function fillBrief() {
    setInputValue(container.querySelector<HTMLInputElement>('input[name="deckName"]')!, "Midterm");
    setInputValue(
      container.querySelector<HTMLInputElement>('input[name="subject"]')!,
      "Linear Algebra",
    );
  }

  it("blocks submission during uploads, queued, and running jobs, then allows resubmission after completion", async () => {
    const firstModule = makeModule("mod_1", "week1.pdf");
    const secondModule = makeModule("mod_2", "week2.pdf");
    const uploadDeferred = createDeferred<ModuleItem[]>();
    mockedApi.uploadModules.mockReturnValue(uploadDeferred.promise);
    mockedApi.startGeneration.mockResolvedValue(makeJob("queued"));

    await renderWorkshop([firstModule]);

    const checkbox = container.querySelector<HTMLInputElement>('input[type="checkbox"]')!;
    await act(async () => {
      checkbox.click();
      fillBrief();
    });

    const fileInput = container.querySelector<HTMLInputElement>('input[type="file"]')!;
    const file = new File(["pdf"], "week2.pdf", { type: "application/pdf" });
    Object.defineProperty(fileInput, "files", { value: [file], configurable: true });
    await act(async () => {
      fileInput.dispatchEvent(new Event("change", { bubbles: true }));
    });

    const button = container.querySelector<HTMLButtonElement>('button[type="submit"]')!;
    await vi.waitFor(async () => {
      await flush();
      expect(mockedApi.uploadModules).toHaveBeenCalledTimes(1);
      expect(button.disabled).toBe(true);
      expect(button.textContent).toBe("Uploading materials…");
    });

    await submitForm(container);
    expect(mockedApi.startGeneration).toHaveBeenCalledTimes(0);

    mockedApi.listModules.mockResolvedValue([firstModule, secondModule]);
    await act(async () => {
      uploadDeferred.resolve([secondModule]);
      await uploadDeferred.promise;
    });

    await vi.waitFor(async () => {
      await flush();
      expect(button.disabled).toBe(false);
      expect(button.textContent).toBe("Generate deck →");
    });

    await submitForm(container);
    await vi.waitFor(async () => {
      await flush();
      expect(mockedApi.startGeneration).toHaveBeenCalledTimes(1);
      expect(button.disabled).toBe(true);
      expect(button.textContent).toBe("Generation in progress");
    });
    expect(mockedApi.startGeneration.mock.calls[0]?.[0]).toMatchObject({
      deckName: "Midterm",
      subject: "Linear Algebra",
      moduleIds: ["mod_1", "mod_2"],
    });

    await submitForm(container);
    await submitForm(container);
    expect(mockedApi.startGeneration).toHaveBeenCalledTimes(1);

    await act(async () => {
      onJobUpdate?.(makeJob("running"));
    });
    expect(button.disabled).toBe(true);
    expect(button.textContent).toBe("Generation in progress");
    await submitForm(container);
    expect(mockedApi.startGeneration).toHaveBeenCalledTimes(1);

    await act(async () => {
      onJobUpdate?.(makeJob("complete"));
    });
    expect(button.disabled).toBe(false);
    expect(button.textContent).toBe("Generate deck →");

    mockedApi.startGeneration.mockResolvedValueOnce(makeJob("queued", { id: "gen_2" }));
    await submitForm(container);
    await vi.waitFor(async () => {
      await flush();
      expect(mockedApi.startGeneration).toHaveBeenCalledTimes(2);
    });
  });

  describe("earlier files from the subject", () => {
    async function generateWith(tickBox: boolean) {
      mockedApi.startGeneration.mockResolvedValue(makeJob("queued"));
      await renderWorkshop([makeModule("mod_1", "week1.pdf")]);
      const earlierFiles = container.querySelector<HTMLInputElement>(
        'input[name="includeSubjectMemory"]',
      )!;
      expect(earlierFiles.checked).toBe(false);
      await act(async () => {
        container.querySelector<HTMLInputElement>('input[type="checkbox"]')!.click();
        fillBrief();
        if (tickBox) earlierFiles.click();
      });
      await submitForm(container);
      await vi.waitFor(() => expect(mockedApi.startGeneration).toHaveBeenCalledTimes(1));
      return mockedApi.startGeneration.mock.calls[0]?.[0];
    }

    it("is unchecked at first and sends false", async () => {
      expect(await generateWith(false)).toMatchObject({ includeSubjectMemory: false });
    });

    it("sends true once the box is ticked", async () => {
      expect(await generateWith(true)).toMatchObject({ includeSubjectMemory: true });
    });

    it("labels the box in plain words", async () => {
      await renderWorkshop([]);
      expect(container.textContent).toContain("Also use earlier files from this subject");
      await vi.waitFor(() => {
        expect(container.textContent).toContain("Your uploaded modules will appear here");
      });
    });
  });

  it("shows an error instead of the empty shelf when the module list fails to load", async () => {
    mockedApi.listModules.mockRejectedValue(new Error("down"));
    await act(async () => {
      root.render(
        <QueryClientProvider client={queryClient}>
          <DeckWorkshop />
        </QueryClientProvider>,
      );
    });
    await vi.waitFor(async () => {
      await flush();
      expect(container.textContent).toContain("The module library could not load.");
      expect(container.textContent).not.toContain("Your uploaded modules will appear here");
    });
  });

  it("hides the empty shelf when a refetch fails after an empty load", async () => {
    mockedApi.listModules.mockResolvedValueOnce([]);
    await act(async () => {
      root.render(
        <QueryClientProvider client={queryClient}>
          <DeckWorkshop />
        </QueryClientProvider>,
      );
    });
    await vi.waitFor(async () => {
      await flush();
      expect(container.textContent).toContain("Your uploaded modules will appear here");
    });

    mockedApi.listModules.mockRejectedValueOnce(new Error("down"));
    await act(async () => {
      await queryClient.refetchQueries({ queryKey: ["modules"] });
    });
    await vi.waitFor(async () => {
      await flush();
      expect(container.textContent).toContain("The module library could not load.");
      expect(container.textContent).not.toContain("Your uploaded modules will appear here");
    });
  });

  it("keeps loaded modules visible when a background refetch fails", async () => {
    const firstModule = makeModule("mod_1", "week1.pdf");
    mockedApi.listModules.mockResolvedValueOnce([firstModule]);
    await act(async () => {
      root.render(
        <QueryClientProvider client={queryClient}>
          <DeckWorkshop />
        </QueryClientProvider>,
      );
    });
    await vi.waitFor(async () => {
      await flush();
      expect(
        container.querySelectorAll('input[type="checkbox"]:not([name="includeSubjectMemory"])')
          .length,
      ).toBe(1);
    });

    mockedApi.listModules.mockRejectedValueOnce(new Error("down"));
    await act(async () => {
      await queryClient.refetchQueries({ queryKey: ["modules"] });
    });
    await vi.waitFor(async () => {
      await flush();
      expect(container.textContent).toContain("The module library could not load.");
      expect(container.textContent).toContain("week1.pdf");
      expect(
        container.querySelectorAll('input[type="checkbox"]:not([name="includeSubjectMemory"])')
          .length,
      ).toBe(1);
    });
  });

  it("shows a loading message instead of the empty shelf while modules load", async () => {
    mockedApi.listModules.mockReturnValue(new Promise(() => {}));
    await act(async () => {
      root.render(
        <QueryClientProvider client={queryClient}>
          <DeckWorkshop />
        </QueryClientProvider>,
      );
    });
    expect(container.textContent).toContain("Reading uploaded modules…");
    expect(container.textContent).not.toContain("Your uploaded modules will appear here");
    expect(
      container.querySelectorAll('input[type="checkbox"]:not([name="includeSubjectMemory"])')
        .length,
    ).toBe(0);
  });

  it("permits another submission after a generation job fails", async () => {
    const firstModule = makeModule("mod_1", "week1.pdf");
    const generationDeferred = createDeferred<GenerationJob>();
    mockedApi.startGeneration.mockReturnValueOnce(generationDeferred.promise);

    await renderWorkshop([firstModule]);

    const checkbox = container.querySelector<HTMLInputElement>('input[type="checkbox"]')!;
    await act(async () => {
      checkbox.click();
      fillBrief();
    });

    const button = container.querySelector<HTMLButtonElement>('button[type="submit"]')!;
    await submitForm(container);
    await vi.waitFor(async () => {
      await flush();
      expect(mockedApi.startGeneration).toHaveBeenCalledTimes(1);
      expect(button.disabled).toBe(true);
      expect(button.textContent).toBe("Generation in progress");
    });

    await submitForm(container);
    expect(mockedApi.startGeneration).toHaveBeenCalledTimes(1);

    await act(async () => {
      generationDeferred.resolve(makeJob("queued"));
      await generationDeferred.promise;
    });
    await vi.waitFor(async () => {
      await flush();
      expect(onJobUpdate).not.toBeNull();
      expect(button.disabled).toBe(true);
    });

    await act(async () => {
      onJobUpdate?.(makeJob("failed"));
    });
    expect(button.disabled).toBe(false);
    expect(button.textContent).toBe("Generate deck →");

    mockedApi.startGeneration.mockResolvedValueOnce(makeJob("queued", { id: "gen_2" }));
    await submitForm(container);
    await vi.waitFor(async () => {
      await flush();
      expect(mockedApi.startGeneration).toHaveBeenCalledTimes(2);
    });
  });
});
