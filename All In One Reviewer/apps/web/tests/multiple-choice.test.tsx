import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { MultipleChoiceQuestion } from "../components/study/study-session";

const card = {
  id: 1,
  type: "multiple_choice" as const,
  question: "Pick one",
  options: ["Alpha", "Beta", "Gamma"],
};

function buttons(props: { resolved: boolean; correctChoice: string | null; missed?: string[] }) {
  const html = renderToStaticMarkup(
    <MultipleChoiceQuestion
      card={card}
      disabledChoices={props.missed ?? []}
      correctChoice={props.correctChoice}
      resolved={props.resolved}
      pending={false}
      onSelect={() => {}}
    />,
  );
  return { html, tags: html.match(/<button[^>]*>/g) ?? [] };
}

describe("multiple choice locking", () => {
  it("leaves every choice open before the card is resolved", () => {
    const { tags } = buttons({ resolved: false, correctChoice: null });
    expect(tags).toHaveLength(3);
    expect(tags.some((tag) => tag.includes("disabled"))).toBe(false);
  });

  it("locks every choice once resolved and marks only the correct one", () => {
    const { html, tags } = buttons({ resolved: true, correctChoice: "Beta", missed: ["Alpha"] });
    expect(tags.every((tag) => tag.includes("disabled"))).toBe(true);
    expect(tags.filter((tag) => tag.includes('aria-checked="true"'))).toHaveLength(1);
    expect(tags[1]).toContain('aria-checked="true"');
    expect(html).toContain("Press Enter for the next question.");
  });
});
