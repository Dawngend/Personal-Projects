import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { TodayView } from "../components/today/today-screen";
import type { DeckSummary, Today } from "../lib/contracts";

vi.mock("@/lib/api", () => ({ api: {} }));

function deck(id: number, name: string, newCards: number): DeckSummary {
  return {
    id,
    name,
    subject: "Math",
    modules: [],
    cardCount: 20,
    questionTypes: {},
    totalMisses: 0,
    progress: { new: newCards, learning: 0, mastered: 0, due: 0 },
  };
}

function render(today: Today, decks: DeckSummary[]) {
  return renderToStaticMarkup(
    <TodayView
      today={{ data: today, isLoading: false, isError: false }}
      decks={decks}
      onStart={() => {}}
      starting={false}
      startError={null}
    />,
  );
}

describe("Today screen", () => {
  it("lists decks with due cards before decks with new cards", () => {
    const html = render(
      {
        date: "2027-01-01",
        dueCount: 4,
        decks: [
          { deckId: 1, name: "Calculus", subject: "Math", due: 4, sessionSize: 4, catchUpDays: 1 },
        ],
      },
      [deck(1, "Calculus", 0), deck(2, "Statistics", 6)],
    );
    expect(html.match(/>Start</g)).toHaveLength(1);
    expect(html).toContain("6 new");
    expect(html.indexOf("Calculus")).toBeLessThan(html.indexOf("Statistics"));
  });

  it("explains the catch-up and holds back new cards for a deck with a big pile", () => {
    const html = render(
      {
        date: "2027-01-01",
        dueCount: 212,
        decks: [
          {
            deckId: 1,
            name: "Calculus",
            subject: "Math",
            due: 212,
            sessionSize: 30,
            catchUpDays: 8,
          },
        ],
      },
      [{ ...deck(1, "Calculus", 6), progress: { new: 6, learning: 0, mastered: 0, due: 212 } }],
    );
    expect(html).toContain("30 of 212 for today. At this pace you catch up in 8 days.");
    expect(html).toContain("New cards wait until 30 or fewer are due.");
    expect(html).not.toContain("New cards to learn");
  });

  it("catches up at 31 due but leaves a deck with 30 due alone and still offers its new cards", () => {
    const html = render(
      {
        date: "2027-01-01",
        dueCount: 61,
        decks: [
          {
            deckId: 1,
            name: "Calculus",
            subject: "Math",
            due: 31,
            sessionSize: 30,
            catchUpDays: 2,
          },
          {
            deckId: 2,
            name: "Statistics",
            subject: "Math",
            due: 30,
            sessionSize: 30,
            catchUpDays: 1,
          },
        ],
      },
      [
        { ...deck(1, "Calculus", 6), progress: { new: 6, learning: 0, mastered: 0, due: 31 } },
        { ...deck(2, "Statistics", 4), progress: { new: 4, learning: 0, mastered: 0, due: 30 } },
      ],
    );
    expect(html).toContain("30 of 31 for today. At this pace you catch up in 2 days.");
    expect(html.match(/At this pace you catch up/g)).toHaveLength(1);
    expect(html).toContain("New cards to learn");
    expect(html).toContain("4 new");
    expect(html).not.toContain("6 new");
  });

  it("shows a calm message and one next step when nothing is due", () => {
    const html = render({ date: "2027-01-01", dueCount: 0, decks: [] }, []);
    expect(html).toContain("Nothing is due right now");
    expect(html).not.toContain(">Start<");
    expect(html).toContain('href="/decks/new"');
    expect(html).toContain("Upload your first material");
  });

  it("points the next step at new cards when a deck has some", () => {
    const html = render({ date: "2027-01-01", dueCount: 0, decks: [] }, [deck(2, "Statistics", 6)]);
    expect(html).toContain("Learn new cards in Statistics");
  });
});
