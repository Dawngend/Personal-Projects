import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";
import { MathText, splitMathText } from "../components/notes/math-text";
import { NoteDetailView } from "../components/notes/note-detail";
import { NoteDetailSchema, type NoteContent } from "../lib/contracts";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("@/lib/api", () => ({ api: {} }));

function renderNote(summary: string, content: Partial<NoteContent> = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } });
  client.setQueryData(
    ["note", 1],
    NoteDetailSchema.parse({
      id: 1,
      title: "Python notes",
      subject: "Machine learning",
      moduleIds: [],
      createdAt: "2026-12-04",
      updatedAt: "2026-12-04",
      content: {
        sections: [
          {
            heading: "Training",
            summary,
            keyTerms: [],
            properties: [],
            workedExamples: [],
            commonMistakes: [],
            sourceRefs: [],
          },
        ],
        formulaSheet: [],
        selfCheck: [],
        ...content,
      },
    }),
  );
  const markup = renderToStaticMarkup(
    createElement(QueryClientProvider, { client }, createElement(NoteDetailView, { noteId: 1 })),
  );
  client.clear();
  return markup;
}

describe("code in generated notes", () => {
  it.each(["```python", "```", "~~~python", "~~~"])(
    "preserves every code line and indentation with %s fences",
    (opening) => {
      const code = [
        "",
        "1. Do not parse this as a list",
        "X_train, X_test, y_train, y_test = train_test_split(...)",
        "if ready:",
        "    for row in X_train:",
        "        print(row, coef_)",
        "",
        "# Not a heading",
        "| Not | a table |",
        "Memory Aid: keep this as code",
        "$x_1$ and a_{ij}",
        "",
      ].join("\n");
      const markup = renderNote(`Before\n${opening}\n${code}${opening.slice(0, 3)}\nAfter`);
      expect(markup.match(/<pre\b[^>]*><code>([\s\S]*?)<\/code><\/pre>/)?.[1]).toBe(code);
      expect(markup).not.toContain("katex");
      expect(markup).not.toContain("<ol");
      expect(markup).not.toContain("<ul");
      expect(markup).not.toContain("<table");
      expect(markup).toContain("Before\n");
      expect(markup).toContain("After");
    },
  );

  it("requires a matching fence at least as long as the opening fence", () => {
    const code = "    first\n```\n~~~\n    last\n";
    const markup = renderNote(`\`\`\`\`python\n${code}\`\`\`\`\n$x_1$`);
    expect(markup.match(/<pre\b[^>]*><code>([\s\S]*?)<\/code><\/pre>/)?.[1]).toBe(code);
    expect(markup).toContain('class="katex"');
  });

  it("keeps fenced code out of paragraphs in self-check answers", () => {
    const markup = renderNote("A summary", {
      selfCheck: [{ question: "Show the code", answer: "```\n    X_train\n```" }],
    });
    expect(markup).toMatch(/<div[^>]*><pre[^>]*><code>    X_train\n<\/code><\/pre><\/div>/);
    expect(markup).not.toMatch(/<p[^>]*>\s*<pre/);
  });

  it("escapes code instead of injecting model HTML", () => {
    const markup = renderNote("```html\n<script>alert(1)</script>\n```");
    expect(markup).toContain("<code>&lt;script&gt;alert(1)&lt;/script&gt;\n</code>");
    expect(markup).not.toContain("<script>");
  });
});

describe("literal code and identifiers beside math", () => {
  it("keeps identifiers literal while preserving braced and delimited math", () => {
    const text = "Use coef_, X_train, y_pred, n_neighbors, train_test_split, x_1 and a_i; then a_{ij} and $x_1$.";
    expect(splitMathText(text)).toEqual([
      { kind: "text", source: "Use coef_, X_train, y_pred, n_neighbors, train_test_split, x_1 and a_i; then " },
      { kind: "math", source: "a_{ij}", display: false },
      { kind: "text", source: " and " },
      { kind: "math", source: "x_1", display: false },
      { kind: "text", source: "." },
    ]);
    const markup = renderToStaticMarkup(createElement(MathText, null, text));
    expect(markup).toContain("Use coef_, X_train, y_pred, n_neighbors, train_test_split, x_1 and a_i; then ");
    expect(markup.match(/class="katex"/g)).toHaveLength(2);
  });

  it("renders backticks as inline code without interpreting math or HTML", () => {
    const source = "$x_1$ a_{ij} \\begin{bmatrix}1\\end{bmatrix} <value>";
    const markup = renderToStaticMarkup(createElement(MathText, null, `Use \`${source}\` here.`));
    expect(splitMathText(`\`${source}\``)).toEqual([{ kind: "code", source }]);
    expect(markup).toContain(`<code>${source.replace("<value>", "&lt;value&gt;")}</code>`);
    expect(markup).not.toContain("katex");
  });
});
