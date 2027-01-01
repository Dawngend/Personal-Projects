// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import SearchPage from "../app/search/page";

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(window.location.search),
}));

it("opens a saved search with focus and links each match to the right note or deck", async () => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  window.history.replaceState(null, "", "/search?q=normal");
  const fetch = vi.fn().mockResolvedValue(
    Response.json({
      notes: [{ id: 3, title: "Schema design", subject: "Databases", snippet: "Use normalization." }],
      cards: [
        {
          id: 8,
          deckId: 2,
          title: "Database review",
          subject: "Databases",
          snippet: "Why use normalization?",
        },
      ],
    }),
  );
  vi.stubGlobal("fetch", fetch);
  const container = document.body.appendChild(document.createElement("div"));
  const root = createRoot(container);
  const queryClient = new QueryClient();
  try {
    await act(async () => {
      root.render(
        <QueryClientProvider client={queryClient}>
          <SearchPage />
        </QueryClientProvider>,
      );
    });
    const input = container.querySelector<HTMLInputElement>('input[type="search"]');
    expect(document.activeElement).toBe(input);
    expect(input?.value).toBe("normal");
    await vi.waitFor(async () => {
      await act(async () => {});
      const note = container.querySelector('section[aria-label="Notes"] a');
      const card = container.querySelector('section[aria-label="Cards"] a');
      expect(note?.getAttribute("href")).toBe("/notes/3");
      expect(note?.textContent).toContain("Use normalization.");
      expect(card?.getAttribute("href")).toBe("/decks/2");
      expect(card?.textContent).toContain("Why use normalization?");
    });
    expect(fetch.mock.calls[0]?.[0]).toBe("/api/v1/search?q=normal");
  } finally {
    await act(async () => root.unmount());
    queryClient.clear();
    container.remove();
    window.history.replaceState(null, "", "/");
    vi.unstubAllGlobals();
  }
});
