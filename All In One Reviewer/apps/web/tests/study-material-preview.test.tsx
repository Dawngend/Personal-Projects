// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { StudyMaterialPreview } from "../components/deck/study-material-preview";

let root: Root;
let form: HTMLFormElement;
const submit = vi.fn((event: Event) => event.preventDefault());

beforeEach(async () => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  form = document.createElement("form");
  form.addEventListener("submit", submit);
  document.body.append(form);
  root = createRoot(form);
  await act(async () => root.render(<StudyMaterialPreview />));
});

afterEach(async () => {
  await act(async () => root.unmount());
  form.remove();
  submit.mockClear();
  vi.unstubAllGlobals();
});

it("starts closed and opens and closes through the native disclosure", async () => {
  const details = form.querySelector("details")!;
  const summary = details.querySelector("summary")!;
  expect(summary.textContent).toBe("See a study example");
  expect(details.open).toBe(false);

  await act(async () => summary.click());
  expect(details.open).toBe(true);
  expect(details.textContent).toContain("Precision and recall");

  await act(async () => summary.click());
  expect(details.open).toBe(false);
  expect(submit).not.toHaveBeenCalled();
});

it("exposes the complete worked state at either range endpoint", async () => {
  await act(async () => form.querySelector("summary")!.click());
  const range = form.querySelector<HTMLInputElement>('input[type="range"]')!;
  const comparison = range.closest('[role="group"]')!;
  const setValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;

  expect(range.value).toBe("50");
  for (const [value, label, content] of [
    ["0", "Source slide", "8 true positives, 2 false positives, 4 false negatives."],
    ["100", "Reviewer note", "Precision = 8 / (8 + 2) = 80%. Recall = 8 / (8 + 4) ≈ 66.7%."],
  ]) {
    await act(async () => {
      setValue.call(range, value);
      range.dispatchEvent(new Event("input", { bubbles: true }));
    });
    expect(range.getAttribute("aria-valuetext")).toBe(label);
    const readablePanels = Array.from(comparison.querySelectorAll("h4"))
      .filter((heading) => !heading.closest('[aria-hidden="true"], [hidden]'))
      .map((heading) => heading.parentElement!.textContent);
    expect(readablePanels).toEqual([expect.stringContaining(content)]);
  }
  expect(submit).not.toHaveBeenCalled();
});

it("shows either complete panel from its named button without submitting form values", async () => {
  await act(async () => form.querySelector("summary")!.click());
  const range = form.querySelector<HTMLInputElement>('input[type="range"]')!;
  const buttons = Array.from(form.querySelectorAll("button"));

  for (const [name, value] of [
    ["Show reviewer note", "100"],
    ["Show source slide", "0"],
  ]) {
    const button = buttons.find((candidate) => candidate.textContent === name)!;
    await act(async () => button.click());
    expect(range.value).toBe(value);
  }
  expect(Array.from(new FormData(form))).toEqual([]);
  expect(submit).not.toHaveBeenCalled();
});
