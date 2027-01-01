// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { setTimeout as sleep } from "node:timers/promises";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { StudySession } from "../components/study/study-session";

const mocks = vi.hoisted(() => ({
  getSession: vi.fn(),
  submitAnswer: vi.fn(),
  advanceSession: vi.fn(),
  revealSolution: vi.fn(),
  getSessionSummary: vi.fn(),
  startSession: vi.fn(),
}));
vi.mock("@/lib/api", () => ({ api: mocks }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: () => {} }) }));

const session = {
  id: "quiz_1",
  deck: { id: 1, name: "Deck" },
  totalQuestions: 2,
  currentIndex: 0,
  complete: false,
  card: {
    id: 1,
    type: "multiple_choice",
    question: "Pick one",
    options: ["Alpha", "Beta", "Gamma"],
  },
};

let root: Root;
let container: HTMLElement;

// react-query tells React about changes on a timer, so steps wait for timer ticks.
async function mount(selector = "[role=radio]") {
  const queryClient = new QueryClient();
  await act(async () => {
    root.render(
      <QueryClientProvider client={queryClient}>
        <StudySession sessionId="quiz_1" />
      </QueryClientProvider>,
    );
  });
  await vi.waitFor(async () => {
    await act(async () => sleep(0));
    expect(container.querySelector(selector)).not.toBeNull();
  });
  return queryClient;
}

async function press(key: string, target: EventTarget = window) {
  await act(async () => {
    target.dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true }));
  });
  await act(async () => sleep(0));
}

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  sessionStorage.clear();
  mocks.getSession.mockResolvedValue(session);
  mocks.submitAnswer.mockResolvedValue({ correct: true, complete: true, feedback: "Right." });
  // Never resolves, so the "advancing" state stays in place for a second Enter.
  mocks.advanceSession.mockReturnValue(new Promise(() => {}));
  container = document.createElement("div");
  document.body.append(container);
  root = createRoot(container);
});

afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  vi.clearAllMocks();
});

it("restores both drafts on reload but starts empty when the same card returns", async () => {
  const problem = { ...session, card: { id: 1, type: "problem", question: "2 + 2?" } };
  mocks.getSession.mockResolvedValue(problem);
  const answer = () => container.querySelector<HTMLInputElement>("#problem-answer")!;
  const scratch = () => container.querySelector<HTMLTextAreaElement>("#problem-scratch")!;
  await mount("#problem-answer");
  await act(async () => {
    for (const [field, value] of [
      [answer(), "3"],
      [scratch(), "2 + 2"],
    ] as const) {
      // Use the native setter so React sees the input event as a user edit.
      Reflect.set(Object.getPrototypeOf(field), "value", value, field);
      field.dispatchEvent(new Event("input", { bubbles: true }));
    }
  });

  await act(async () => root.render(null));
  const client = await mount("#problem-answer");
  expect(answer().value).toBe("3");
  expect(scratch().value).toBe("2 + 2");

  await act(async () => {
    client.setQueryData(["session", session.id], { ...problem, currentIndex: 1 });
    await sleep(0);
  });
  expect(answer().value).toBe("");
  expect(scratch().value).toBe("");
});

it.each(["retry", "reveal"])("labels advances after a %s", async (action) => {
  const last = {
    ...session,
    currentIndex: 1,
    card: { id: 2, type: "problem", question: "2 + 2?" },
  };
  const updated = { ...last, totalQuestions: 3, requeued: 1 };
  mocks.getSession.mockResolvedValueOnce(session).mockResolvedValue(updated);
  mocks.advanceSession
    .mockResolvedValueOnce(last)
    .mockResolvedValueOnce({ ...updated, currentIndex: 2, requeued: 0 });
  mocks.revealSolution.mockResolvedValue({ expectedAnswer: "4", solutionSteps: [] });

  await mount();
  await press("1");
  await press("Enter");
  const answer = () => container.querySelector<HTMLInputElement>("#problem-answer")!;
  const enterAnswer = async (value: string) => {
    await act(async () => {
      Reflect.set(HTMLInputElement.prototype, "value", value, answer());
      answer().dispatchEvent(new Event("input", { bubbles: true }));
    });
  };
  await enterAnswer("3");
  if (action === "retry") {
    mocks.submitAnswer.mockResolvedValueOnce({
      correct: false,
      complete: false,
      feedback: "Try again.",
    });
    await press("Enter", answer());
    expect(container.textContent).toContain("Try again.");
    expect(answer().value).toBe("3");
    await enterAnswer("4");
    await press("Enter", answer());
    expect(container.textContent).toContain("Right.");
    expect(answer().value).toBe("4");
  } else {
    const reveal = Array.from(container.querySelectorAll("button")).find(
      (button) => button.textContent === "Reveal worked solution",
    )!;
    await act(async () => reveal.click());
    await act(async () => sleep(0));
    expect(container.textContent).toContain("Worked solution revealed.");
    expect(answer().value).toBe("3");
  }

  expect(container.textContent).toContain("Next question →");
  expect(container.textContent).not.toContain("View session summary");
  await press("Enter");
  expect(answer().value).toBe("");
  await enterAnswer("4");
  await press("Enter", answer());
  expect(container.textContent).toContain("View session summary →");
});

describe("study session keyboard", () => {
  it("checks a nonempty problem answer once and ignores Enter while pending or resolved", async () => {
    mocks.getSession.mockResolvedValue({
      ...session,
      card: { id: 1, type: "problem", question: "2 + 2?" },
    });
    let resolveGrade: (value: unknown) => void = () => {};
    mocks.submitAnswer.mockReturnValueOnce(
      new Promise((resolve) => {
        resolveGrade = resolve;
      }),
    );
    await mount("#problem-answer");
    const answer = container.querySelector<HTMLInputElement>("#problem-answer")!;
    const check = container.querySelector("button")!;
    await press("Enter", answer);
    expect(mocks.submitAnswer).not.toHaveBeenCalled();

    await act(async () => {
      Reflect.set(HTMLInputElement.prototype, "value", "4", answer);
      answer.dispatchEvent(new Event("input", { bubbles: true }));
    });
    await press("Enter", answer);
    expect(mocks.submitAnswer).toHaveBeenCalledWith("quiz_1", 1, { type: "problem", value: "4" });
    expect(check.textContent).toBe("Checking…");
    expect(check.disabled).toBe(true);
    await press("Enter", answer);

    await act(async () => {
      resolveGrade({ correct: true, complete: true, feedback: "Right." });
      await sleep(0);
    });
    expect(check.textContent).toBe("Check answer");
    await press("Enter", answer);
    expect(mocks.submitAnswer).toHaveBeenCalledTimes(1);
    expect(mocks.advanceSession).not.toHaveBeenCalled();
  });

  it("replaces number shortcuts with Checking… while a choice is pending", async () => {
    mocks.submitAnswer.mockReturnValueOnce(new Promise(() => {}));
    await mount();
    await press("2");
    expect(container.querySelector("[role=radiogroup] p")?.textContent).toBe("Checking…");
    await press("1");
    expect(mocks.submitAnswer).toHaveBeenCalledTimes(1);
  });

  it("submits a choice with its number key before the card is resolved", async () => {
    await mount();
    await press("2");
    expect(mocks.submitAnswer).toHaveBeenCalledTimes(1);
    expect(mocks.submitAnswer).toHaveBeenCalledWith("quiz_1", 1, {
      type: "multiple_choice",
      value: "Beta",
    });
  });

  it("ignores number keys once the card is resolved", async () => {
    await mount();
    await press("2");
    await press("1");
    await press("3");
    expect(mocks.submitAnswer).toHaveBeenCalledTimes(1);
    const choices = container.querySelectorAll<HTMLButtonElement>('[role="radio"]');
    expect([...choices].every((choice) => choice.disabled)).toBe(true);
    expect(choices[1].getAttribute("aria-checked")).toBe("true");
  });

  it("does not advance on Enter before the card is resolved", async () => {
    await mount();
    await press("Enter");
    expect(mocks.advanceSession).not.toHaveBeenCalled();
  });

  it("advances exactly once however many times Enter is pressed", async () => {
    await mount();
    await press("2");
    await press("Enter");
    await press("Enter");
    expect(mocks.advanceSession).toHaveBeenCalledTimes(1);
  });

  it("leaves Enter alone on the summary once the session is complete", async () => {
    mocks.advanceSession.mockResolvedValue({ ...session, complete: true, card: null });
    mocks.getSessionSummary.mockResolvedValue({
      correct: 1,
      attempted: 1,
      totalQuestions: 1,
      missedCardIds: [],
      revealedCardIds: [],
      complete: true,
    });
    await mount();
    await press("2");
    await press("Enter");
    await vi.waitFor(async () => {
      await act(async () => sleep(0));
      expect(container.textContent).toContain("Trace recorded.");
    });
    const link = container.querySelector("a[href='/decks/1']") as HTMLElement;
    const enter = new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true });
    await act(async () => {
      link.dispatchEvent(enter);
    });
    expect(enter.defaultPrevented).toBe(false);
    expect(mocks.advanceSession).toHaveBeenCalledTimes(1);
  });
});
