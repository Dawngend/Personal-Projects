// @vitest-environment jsdom
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { act, useState } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ModuleShelf } from "../components/deck/module-shelf";
import type { ModuleItem } from "../lib/contracts";

const stylesheet = readFileSync(resolve("app/globals.css"), "utf8");
const longFilename = `${"W".repeat(56)}.pdf`;
const modules: ModuleItem[] = [
  {
    id: "mod_1",
    filename: "Lecture.pdf",
    mediaType: "application/pdf",
    sizeBytes: 1024,
    contentHash: "sha256:module-1",
    extractionStatus: "pending",
    duplicate: false,
  },
  {
    id: "mod_2",
    filename: longFilename,
    mediaType: "application/pdf",
    sizeBytes: 2048,
    contentHash: "sha256:module-2",
    extractionStatus: "ready",
    duplicate: true,
  },
];

const onChange = vi.fn<(ids: string[]) => void>();

function Shelf() {
  const [selected, setSelected] = useState<string[]>([]);
  return (
    <ModuleShelf
      modules={modules}
      selected={selected}
      onChange={(ids) => {
        onChange(ids);
        setSelected(ids);
      }}
    />
  );
}

describe("ModuleShelf", () => {
  let container: HTMLDivElement;
  let root: Root;
  let style: HTMLStyleElement;

  beforeEach(async () => {
    vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
    onChange.mockClear();
    style = document.head.appendChild(document.createElement("style"));
    style.textContent = stylesheet;
    container = document.body.appendChild(document.createElement("div"));
    root = createRoot(container);
    await act(async () => root.render(<Shelf />));
  });

  afterEach(async () => {
    await act(async () => root.unmount());
    container.remove();
    style.remove();
    vi.unstubAllGlobals();
  });

  it("keeps the labeled checkbox visible and gives the filename the flexible track", () => {
    const [, row] = container.querySelectorAll("li");
    const checkbox = row.querySelector<HTMLInputElement>('input[type="checkbox"]')!;
    const label = checkbox.labels![0];
    const filename = label.querySelector("strong")!;
    const size = label.querySelector("code")!;
    const checkboxStyle = getComputedStyle(checkbox);

    expect.soft(checkboxStyle.opacity || "1").toBe("1");
    expect.soft(checkboxStyle.position).not.toMatch(/^(absolute|fixed)$/);
    expect.soft(checkboxStyle.display).not.toBe("none");
    expect.soft(checkboxStyle.visibility).not.toBe("hidden");
    expect(filename.textContent).toBe(longFilename);
    // jsdom reports CSS declarations, not track widths or rendered lines.
    const labelStyle = getComputedStyle(label);
    expect.soft(labelStyle.display).toBe("grid");
    expect.soft(labelStyle.gridTemplateColumns).toMatch(/^\S+ minmax\(0(?:px)?,\s*1fr\) auto$/);
    expect([...label.children]).toEqual([checkbox, filename.parentElement, size]);
    expect(getComputedStyle(filename).overflowWrap).toBe("anywhere");
  });

  it("toggles only the second module and keeps both reviewer destinations", async () => {
    const [first, second] = container.querySelectorAll<HTMLInputElement>('input[type="checkbox"]');
    expect([...container.querySelectorAll("a")].map((link) => link.getAttribute("href"))).toEqual([
      "/modules/mod_1/reviewer",
      "/modules/mod_2/reviewer",
    ]);
    expect(container.textContent).toContain("Ready for generation");
    expect(container.textContent).toContain("Already uploaded · reused");
    expect([first.checked, second.checked]).toEqual([false, false]);

    await act(async () => second.labels![0].click());
    expect(onChange).toHaveBeenNthCalledWith(1, ["mod_2"]);
    expect([first.checked, second.checked]).toEqual([false, true]);

    await act(async () => second.labels![0].click());
    expect(onChange).toHaveBeenNthCalledWith(2, []);
    expect(onChange).toHaveBeenCalledTimes(2);
    expect([first.checked, second.checked]).toEqual([false, false]);
  });
});
