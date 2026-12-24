// @vitest-environment jsdom
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import { MathPrompt } from "../components/study/math-prompt";

function renderPrompt(text: string) {
  const container = document.createElement("div");
  container.innerHTML = renderToStaticMarkup(<MathPrompt>{text}</MathPrompt>);
  // KaTeX preserves the original TeX in a hidden MathML annotation.
  container.querySelectorAll("annotation").forEach((node) => node.remove());
  return container;
}

it("renders a bracketed matrix as display math without visible TeX", () => {
  const prompt = renderPrompt(String.raw`Transform \[\begin{bmatrix}1&2\\3&4\end{bmatrix}\] now`);
  expect(prompt.querySelectorAll(".katex-display")).toHaveLength(1);
  expect(prompt.textContent).not.toContain("\\begin");
  expect(prompt.textContent).toMatch(/^Transform .* now$/);
});

it("renders single-dollar math inline", () => {
  const prompt = renderPrompt("Find $x+1$.");
  expect(prompt.querySelectorAll(".math-inline .katex")).toHaveLength(1);
  expect(prompt.querySelector(".katex-display")).toBeNull();
  expect(prompt.textContent).not.toContain("$");
});
