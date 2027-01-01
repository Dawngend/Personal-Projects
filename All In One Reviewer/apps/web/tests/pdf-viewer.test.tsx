// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { PdfViewer } from "../components/reviewer/pdf-viewer";

const getDocumentMock = vi.fn();

vi.mock("pdfjs-dist", () => ({
  GlobalWorkerOptions: { workerSrc: "" },
  getDocument: (...args: unknown[]) => getDocumentMock(...args),
}));

type Deferred = {
  promise: Promise<void>;
  resolve: () => void;
  reject: (reason?: unknown) => void;
};

type RenderRecord = {
  pageNumber: number;
  cancel: ReturnType<typeof vi.fn>;
  resolve: () => void;
  reject: (reason: Error) => void;
};

function createDeferred(): Deferred {
  let resolve!: () => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<void>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function createMockPdf(options?: { failGetPage?: Error }) {
  let activeRenders = 0;
  let maxActiveRenders = 0;
  const renders: RenderRecord[] = [];
  const requestedScales: number[] = [];

  const documentProxy = {
    numPages: 3,
    destroy: vi.fn(),
    getPage: vi.fn(async (pageNumber: number) => {
      if (options?.failGetPage) throw options.failGetPage;
      return {
        getViewport: ({ scale }: { scale: number }) => {
          requestedScales.push(scale);
          return { width: 600 * scale, height: 800 * scale };
        },
        render: () => {
          activeRenders += 1;
          maxActiveRenders = Math.max(maxActiveRenders, activeRenders);
          const deferred = createDeferred();
          let settled = false;

          const finish = () => {
            if (settled) return false;
            settled = true;
            activeRenders -= 1;
            return true;
          };

          const cancel = vi.fn(() => {
            if (!finish()) return;
            const cancelledError = new Error("Rendering cancelled");
            cancelledError.name = "RenderingCancelledException";
            deferred.reject(cancelledError);
          });

          renders.push({
            pageNumber,
            cancel,
            resolve: () => {
              if (finish()) deferred.resolve();
            },
            reject: (reason: Error) => {
              if (finish()) deferred.reject(reason);
            },
          });

          return { promise: deferred.promise, cancel };
        },
      };
    }),
  };

  getDocumentMock.mockReturnValue({ promise: Promise.resolve(documentProxy) });

  return {
    documentProxy,
    renders,
    requestedScales,
    getActiveRenders: () => activeRenders,
    getMaxActiveRenders: () => maxActiveRenders,
  };
}

async function mountViewer() {
  await act(async () => {
    root.render(<PdfViewer url="/api/modules/1/file" />);
  });
  await act(async () => {
    await vi.dynamicImportSettled();
  });
}

let container: HTMLDivElement;
let root: Root;

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(
    {} as CanvasRenderingContext2D,
  );
  getDocumentMock.mockReset();
  container = document.createElement("div");
  document.body.append(container);
  root = createRoot(container);
});

afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function getButton(label: string): HTMLButtonElement {
  const button = Array.from(container.querySelectorAll("button")).find(
    (candidate) => candidate.textContent === label,
  );
  if (!button) throw new Error(`Button "${label}" not found`);
  return button;
}

describe("PdfViewer", () => {
  it("cancels superseded renders during fast navigation and ends on Page 3 of 3 with no errors", async () => {
    const pdf = createMockPdf();

    await mountViewer();

    expect(pdf.renders).toHaveLength(1);
    const page1Render = pdf.renders[0];
    expect(page1Render.pageNumber).toBe(1);
    expect(container.textContent).toContain("Page 1 of 3");

    await act(async () => {
      getButton("Next →").click();
    });

    expect(page1Render.cancel).toHaveBeenCalledTimes(1);
    expect(pdf.renders).toHaveLength(2);
    const page2Render = pdf.renders[1];
    expect(page2Render.pageNumber).toBe(2);

    await act(async () => {
      getButton("Next →").click();
    });

    expect(page2Render.cancel).toHaveBeenCalledTimes(1);
    expect(pdf.renders).toHaveLength(3);
    const page3Render = pdf.renders[2];
    expect(page3Render.pageNumber).toBe(3);

    await act(async () => {
      page3Render.resolve();
    });

    expect(pdf.getMaxActiveRenders()).toBeLessThanOrEqual(1);
    expect(pdf.getActiveRenders()).toBe(0);
    expect(pdf.requestedScales).toEqual([1.35, 1.35, 1.35]);
    expect(container.querySelector("span")?.textContent).toBe("Page 3 of 3");
    expect(container.querySelectorAll("p")).toHaveLength(0);
    expect(container.textContent).not.toContain("could not be rendered");
    expect(container.querySelector("canvas")).not.toBeNull();
  });

  it("stays within the PDF page bounds when navigation clicks are batched", async () => {
    createMockPdf();
    await mountViewer();

    await act(async () => {
      const next = getButton("Next →");
      next.click();
      next.click();
      next.click();
    });
    expect(container.textContent).toContain("Page 3 of 3");
    expect(getButton("Next →").disabled).toBe(true);

    await act(async () => {
      const prev = getButton("← Prev");
      prev.click();
      prev.click();
      prev.click();
    });
    expect(container.textContent).toContain("Page 1 of 3");
    expect(getButton("← Prev").disabled).toBe(true);
  });

  it("shows one readable error when getPage rejects", async () => {
    createMockPdf({ failGetPage: new Error("Corrupt page data") });

    await mountViewer();

    const errors = container.querySelectorAll("p");
    expect(errors).toHaveLength(1);
    expect(errors[0].textContent).toBe("This PDF could not be rendered.");
  });

  it("keeps navigation available when page 2 cannot be drawn and renders page 3", async () => {
    const pdf = createMockPdf();
    await mountViewer();

    await act(async () => {
      pdf.renders[0].resolve();
      getButton("Next →").click();
    });
    await act(async () => {
      pdf.renders[1].reject(new Error("Canvas drawing failed"));
    });

    expect(container.textContent).toContain("Page 2 of 3");
    expect(container.querySelector("[role=alert]")?.textContent).toBe(
      "This PDF could not be rendered.",
    );
    expect(getButton("Next →").disabled).toBe(false);
    await act(async () => {
      getButton("Next →").click();
    });
    expect(container.querySelector("[role=alert]")).toBeNull();
    await act(async () => {
      expect(pdf.renders[2].pageNumber).toBe(3);
      pdf.renders[2].resolve();
    });
    expect(container.textContent).toContain("Page 3 of 3");
    expect(container.querySelector("canvas")).not.toBeNull();
  });

  it("shows only the file error when the PDF cannot be opened", async () => {
    getDocumentMock.mockImplementation(() => ({
      promise: Promise.reject(new Error("Invalid PDF")),
    }));
    await mountViewer();

    expect(container.textContent).toBe("This PDF could not be rendered.");
    expect(container.querySelector("button, canvas")).toBeNull();
  });
});
