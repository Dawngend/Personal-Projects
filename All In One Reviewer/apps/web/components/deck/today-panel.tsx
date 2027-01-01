import Link from "next/link";
import type { UseQueryResult } from "@tanstack/react-query";
import type { Today } from "@/lib/contracts";
import styles from "./today-panel.module.css";

type TodayPanelProps = {
  today: Pick<UseQueryResult<Today>, "data" | "isLoading" | "isError">;
  onStart: (deckId: number) => void;
  starting: boolean;
  startError: string | null;
  nextStep: { href: string; label: string };
};

const cards = (count: number) => `${count} ${count === 1 ? "card" : "cards"}`;

type TodayDeck = Today["decks"][number];

/** More cards are due than one session takes. */
export const isBehind = (deck: TodayDeck) => deck.due > deck.sessionSize;

function CatchUp({ deck }: { deck: TodayDeck }) {
  if (!isBehind(deck)) return null;
  return (
    <>
      <small>
        {deck.sessionSize} of {deck.due} for today. At this pace you catch up in {deck.catchUpDays}{" "}
        days.
      </small>
      <small>New cards wait until {deck.sessionSize} or fewer are due.</small>
    </>
  );
}

function TodayBody({ today, onStart, starting, nextStep }: Omit<TodayPanelProps, "startError">) {
  if (today.isLoading) return <p className={styles.state}>Checking what is due…</p>;
  if (today.isError || !today.data)
    return <p className={styles.error}>The API could not load today&apos;s cards.</p>;
  if (today.data.dueCount === 0)
    return (
      <div className={styles.empty}>
        <p className={styles.state}>Nothing is due right now. Your reviews are on track.</p>
        <Link href={nextStep.href}>{nextStep.label}</Link>
      </div>
    );
  return (
    <ul className={styles.decks}>
      {today.data.decks.map((deck) => (
        <li key={deck.deckId}>
          <div>
            <strong>{deck.name}</strong>
            <small>
              {deck.subject} · {cards(deck.due)} due
            </small>
            <CatchUp deck={deck} />
          </div>
          <button type="button" onClick={() => onStart(deck.deckId)} disabled={starting}>
            Start
          </button>
        </li>
      ))}
    </ul>
  );
}

export function TodayPanel({ today, onStart, starting, startError, nextStep }: TodayPanelProps) {
  return (
    <section className={styles.today} aria-labelledby="today-title">
      <p className="eyebrow">Today{today.data ? ` · ${today.data.date}` : ""}</p>
      <h1 id="today-title">
        {today.data?.dueCount ? `${cards(today.data.dueCount)} due` : "Today"}
      </h1>
      <TodayBody today={today} onStart={onStart} starting={starting} nextStep={nextStep} />
      {startError && (
        <p className={styles.error} role="alert">
          {startError}
        </p>
      )}
    </section>
  );
}
