// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import { DeckDetail } from "../components/deck/deck-detail";
import { api } from "../lib/api";

vi.mock("@/lib/api", () => ({ api: { startSession: vi.fn().mockResolvedValue({ id: "quiz_1" }) } }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));

it.each([
  { progress: { new: 29, learning: 1, mastered: 0, due: 0 }, label: "Start new cards →", mode: "new" },
  { progress: { new: 0, learning: 30, mastered: 0, due: 0 }, label: "Nothing due today", mode: null },
  { progress: { new: 29, learning: 1, mastered: 0, due: 1 }, label: "Start due →", mode: "due" },
  { progress: undefined, label: "Start due →", mode: "due" },
])("shows $label for progress $progress", async ({ progress, label, mode }) => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.clearAllMocks();
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } });
  client.setQueryData(["deck", 7], {
    id: 7,
    name: "Algebra",
    subject: "Math",
    modules: [],
    cardCount: 30,
    questionTypes: { problem: 30 },
    totalMisses: 0,
    progress,
  });
  const container = document.createElement("div");
  const root = createRoot(container);
  try {
    await act(async () => {
      root.render(
        <QueryClientProvider client={client}>
          <DeckDetail deckId={7} />
        </QueryClientProvider>,
      );
    });
    const button = container.querySelector("button")!;
    expect(button.textContent).toBe(label);
    expect(button.disabled).toBe(mode === null);
    await act(async () => button.click());
    if (mode === null) expect(api.startSession).not.toHaveBeenCalled();
    else expect(api.startSession).toHaveBeenCalledWith(7, mode);
  } finally {
    await act(async () => root.unmount());
    vi.unstubAllGlobals();
  }
});
