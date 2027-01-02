// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ModuleDropzone } from "../components/deck/module-dropzone";

describe("ModuleDropzone", () => {
  let container: HTMLDivElement;
  let root: Root;
  let onFiles: ReturnType<typeof vi.fn<(files: File[]) => void>>;
  let fileInput: HTMLInputElement;
  let valueAssignments: string[];

  beforeEach(async () => {
    vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
    container = document.body.appendChild(document.createElement("div"));
    root = createRoot(container);
    onFiles = vi.fn<(files: File[]) => void>();
    await act(async () => {
      root.render(<ModuleDropzone onFiles={onFiles} />);
    });
    fileInput = container.querySelector<HTMLInputElement>('input[type="file"]')!;
    valueAssignments = [];
    Object.defineProperty(fileInput, "value", {
      configurable: true,
      get: () => "",
      set: (value: string) => valueAssignments.push(value),
    });
  });

  afterEach(async () => {
    await act(async () => root.unmount());
    container.remove();
    vi.unstubAllGlobals();
  });

  function chooseFiles(files: File[]) {
    Object.defineProperty(fileInput, "files", { configurable: true, value: files });
  }

  async function dispatchChange() {
    await act(async () => {
      fileInput.dispatchEvent(new Event("change", { bubbles: true }));
    });
  }

  it("passes the chosen file on and clears the input", async () => {
    chooseFiles([new File(["pdf"], "week1.pdf")]);

    await dispatchChange();

    expect(onFiles).toHaveBeenCalledTimes(1);
    const files = onFiles.mock.calls[0][0];
    expect(files).toHaveLength(1);
    expect(files[0].name).toBe("week1.pdf");
    expect(valueAssignments).toEqual([""]);
  });

  it("accepts the same file when it is chosen again", async () => {
    chooseFiles([new File(["pdf"], "week1.pdf")]);

    await dispatchChange();
    await dispatchChange();

    expect(onFiles).toHaveBeenCalledTimes(2);
    expect(valueAssignments).toEqual(["", ""]);
  });

  it("clears the input after rejecting a file", async () => {
    chooseFiles([new File(["x"], "notes.docx")]);

    await dispatchChange();

    expect(onFiles).not.toHaveBeenCalled();
    expect(container.textContent).toContain("notes.docx — not a PDF or PPTX");
    expect(valueAssignments).toEqual([""]);
  });
});
