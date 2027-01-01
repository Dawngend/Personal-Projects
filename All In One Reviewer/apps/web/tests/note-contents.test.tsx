import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";
import { NoteDetailView } from "../components/notes/note-detail";
import { NoteDetailSchema } from "../lib/contracts";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("@/lib/api", () => ({ api: {} }));

function section(heading: string) {
  return {
    heading,
    summary: "Text.",
    keyTerms: [],
    properties: [],
    workedExamples: [],
    commonMistakes: [],
    sourceRefs: [],
  };
}

function renderNote(headings: string[]) {
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } });
  client.setQueryData(
    ["note", 1],
    NoteDetailSchema.parse({
      id: 1,
      title: "Long notes",
      subject: "Math",
      moduleIds: [],
      createdAt: "2027-01-01",
      updatedAt: "2027-01-01",
      content: {
        sections: headings.map(section),
        formulaSheet: [{ name: "Area", expression: "a = b", whenToUse: "Always." }],
        selfCheck: [{ question: "Why?", answer: "Because." }],
      },
    }),
  );
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <NoteDetailView noteId={1} />
    </QueryClientProvider>,
  );
}

describe("Note table of contents", () => {
  it("links every part of a long note to its section id", () => {
    const html = renderNote(["Limits", "Derivatives", "Integrals"]);
    const sectionIds = [...html.matchAll(/<section[^>]*id="([^"]+)"/g)].map((match) => match[1]);
    const sideNav = html.match(/<nav[^>]*aria-label="Contents".*?<\/nav>/)?.[0] ?? "";
    const targets = [...sideNav.matchAll(/href="#([^"]+)"/g)].map((match) => match[1]);
    expect(sectionIds).toEqual([
      "section-1",
      "section-2",
      "section-3",
      "formula-sheet",
      "self-check",
    ]);
    expect(targets).toEqual(sectionIds);
    expect(html).toContain("<summary>Contents</summary>");
    expect(html).toContain("<details");
    expect(html).not.toMatch(/<details[^>]* open/);
  });

  it("leaves a short note without one", () => {
    const html = renderNote(["Limits"]);
    expect(html).not.toContain('aria-label="Contents"');
    expect(html).not.toContain("<details");
  });
});
