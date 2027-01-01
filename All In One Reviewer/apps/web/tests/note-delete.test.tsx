// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { setTimeout as sleep } from "node:timers/promises";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";
import { NoteDetailView } from "../components/notes/note-detail";
import { NotesLibrary } from "../components/notes/notes-library";
import { ApiError, api } from "../lib/api";
import { NoteDetailSchema } from "../lib/contracts";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  window.localStorage.clear();
  window.sessionStorage.clear();
});

describe("api.deleteNote", () => {
  it("sends X-AndyHub-Owner-Key and turns 403 into a readable error", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response(null, { status: 204 }))
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ error: { code: "forbidden", message: "Only the owner can delete notes." } }),
          { status: 403, headers: { "Content-Type": "application/json" } },
        ),
      )
      .mockResolvedValueOnce(new Response("Forbidden", { status: 403 }));
    vi.stubGlobal("fetch", fetchMock);

    await api.deleteNote(7, "owner-secret");
    expect(fetchMock).toHaveBeenNthCalledWith(1, "/api/v1/notes/7", {
      method: "DELETE",
      headers: { Accept: "application/json", "X-AndyHub-Owner-Key": "owner-secret" },
    });

    await expect(api.deleteNote(7, "wrong")).rejects.toThrowError(
      new ApiError("Only the owner can delete notes.", 403),
    );
    await expect(api.deleteNote(7, "wrong")).rejects.toThrowError(
      new ApiError("Only the owner can delete notes.", 403),
    );
  });
});

describe("note delete prompt", () => {
  it("prompts for the key on NoteDetailView, sends it, and shows 403 without storing the key", async () => {
    vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
    const deleteSpy = vi
      .spyOn(api, "deleteNote")
      .mockRejectedValueOnce(new ApiError("Only the owner can delete notes.", 403));
    const promptSpy = vi.spyOn(window, "prompt").mockReturnValueOnce(null).mockReturnValueOnce("bad-key");

    const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } });
    client.setQueryData(
      ["note", 1],
      NoteDetailSchema.parse({
        id: 1,
        title: "Protected Note",
        subject: "Math",
        moduleIds: [],
        createdAt: "2027-01-01",
        updatedAt: "2027-01-01",
        content: { sections: [], formulaSheet: [], selfCheck: [] },
      }),
    );

    const container = document.createElement("div");
    const root = createRoot(container);
    try {
      await act(async () => {
        root.render(
          <QueryClientProvider client={client}>
            <NoteDetailView noteId={1} />
          </QueryClientProvider>,
        );
      });
      const deleteButton = [...container.querySelectorAll("button")].find(
        (button) => button.textContent === "Delete",
      )!;

      await act(async () => deleteButton.click());
      expect(deleteSpy).not.toHaveBeenCalled();

      await act(async () => deleteButton.click());
      await vi.waitFor(async () => {
        await act(async () => sleep(0));
        expect(container.querySelector('[role="alert"]')?.textContent).toBe(
          "Only the owner can delete notes.",
        );
      });
      expect(promptSpy).toHaveBeenCalledTimes(2);
      expect(deleteSpy).toHaveBeenCalledWith(1, "bad-key");
      expect(window.localStorage.length).toBe(0);
      expect(window.sessionStorage.length).toBe(0);
    } finally {
      await act(async () => root.unmount());
    }
  });

  it("prompts for the key on NotesLibrary and shows 403 on rejection", async () => {
    vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
    const deleteSpy = vi
      .spyOn(api, "deleteNote")
      .mockRejectedValueOnce(new ApiError("Only the owner can delete notes.", 403));
    vi.spyOn(window, "prompt").mockReturnValueOnce("bad-key");

    const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } });
    client.setQueryData(
      ["notes"],
      [
        {
          id: 5,
          title: "Protected Note",
          subject: "Math",
          moduleIds: [],
          createdAt: "2027-01-01",
          updatedAt: "2027-01-01",
        },
      ],
    );

    const container = document.createElement("div");
    const root = createRoot(container);
    try {
      await act(async () => {
        root.render(
          <QueryClientProvider client={client}>
            <NotesLibrary />
          </QueryClientProvider>,
        );
      });
      const deleteButton = container.querySelector('button[aria-label="Delete Protected Note"]')!;
      await act(async () => (deleteButton as HTMLButtonElement).click());
      await vi.waitFor(async () => {
        await act(async () => sleep(0));
        expect(container.querySelector('[role="alert"]')?.textContent).toBe(
          "Only the owner can delete notes.",
        );
      });
      expect(deleteSpy).toHaveBeenCalledWith(5, "bad-key");
    } finally {
      await act(async () => root.unmount());
    }
  });
});
