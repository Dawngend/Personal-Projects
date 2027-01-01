import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { TodayPanel } from "../components/deck/today-panel";
import type { Today } from "../lib/contracts";

const due: Today = {
  date: "2026-12-04",
  dueCount: 7,
  decks: [
    { deckId: 3, name: "Linear Algebra", subject: "Math", due: 5, sessionSize: 5, catchUpDays: 1 },
    { deckId: 9, name: "ML Basics", subject: "AI", due: 2, sessionSize: 2, catchUpDays: 1 },
  ],
};

function render(
  today: Parameters<typeof TodayPanel>[0]["today"],
  startError: string | null = null,
) {
  return renderToStaticMarkup(
    <TodayPanel
      today={today}
      onStart={() => {}}
      starting={false}
      startError={startError}
      nextStep={{ href: "/decks", label: "Practise any deck" }}
    />,
  );
}

describe("Today panel", () => {
  it("shows the total and one Start button per deck with due cards", () => {
    const html = render({ data: due, isLoading: false, isError: false });
    expect(html).toContain("7 cards due");
    expect(html).toContain("Linear Algebra");
    expect(html).toContain("5 cards due");
    expect(html).toContain("ML Basics");
    expect(html.match(/>Start</g)).toHaveLength(2);
    expect(html).not.toContain("for today");
  });

  it("uses the singular for one due card", () => {
    const html = render({
      data: { ...due, dueCount: 1, decks: [{ ...due.decks[0], due: 1 }] },
      isLoading: false,
      isError: false,
    });
    expect(html).toContain("1 card due");
    expect(html).not.toContain("1 cards");
  });

  it("shows a calm empty state with no Start buttons when nothing is due", () => {
    const html = render({
      data: { date: "2026-12-04", dueCount: 0, decks: [] },
      isLoading: false,
      isError: false,
    });
    expect(html).toContain("Nothing is due right now");
    expect(html).toContain('href="/decks"');
    expect(html).not.toContain(">Start<");
  });

  it("shows loading and error states", () => {
    expect(render({ data: undefined, isLoading: true, isError: false })).toContain(
      "Checking what is due",
    );
    expect(render({ data: undefined, isLoading: false, isError: true })).toContain(
      "could not load today",
    );
  });

  it("shows the reason a session could not start", () => {
    const html = render({ data: due, isLoading: false, isError: false }, "No cards to study.");
    expect(html).toContain("No cards to study.");
  });
});
