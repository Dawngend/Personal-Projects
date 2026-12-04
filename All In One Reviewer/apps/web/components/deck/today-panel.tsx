import type { UseQueryResult } from "@tanstack/react-query";
import type { Today } from "@/lib/contracts";
import styles from "./today-panel.module.css";

type TodayPanelProps = {
  today: Pick<UseQueryResult<Today>, "data" | "isLoading" | "isError">;
  onStart: (deckId: number) => void;
  starting: boolean;
  startError: string | null;
};

const cards = (count: number) => `${count} ${count === 1 ? "card" : "cards"}`;

function TodayBody({ today, onStart, starting }: Omit<TodayPanelProps, "startError">) {
  if (today.isLoading) return <p className={styles.state}>Checking what is due…</p>;
  if (today.isError || !today.data)
    return <p className={styles.error}>The API could not load today&apos;s cards.</p>;
  if (today.data.dueCount === 0)
    return (
      <p className={styles.state}>
        Nothing is due today. Pick any deck below to practise, or come back tomorrow.
      </p>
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
          </div>
          <button type="button" onClick={() => onStart(deck.deckId)} disabled={starting}>
            Start
          </button>
        </li>
      ))}
    </ul>
  );
}

export function TodayPanel({ today, onStart, starting, startError }: TodayPanelProps) {
  return (
    <section className={styles.today} aria-labelledby="today-title">
      <p className="eyebrow">Today{today.data ? ` · ${today.data.date}` : ""}</p>
      <h2 id="today-title">
        {today.data?.dueCount ? `${cards(today.data.dueCount)} due` : "Today"}
      </h2>
      <TodayBody today={today} onStart={onStart} starting={starting} />
      {startError && (
        <p className={styles.error} role="alert">
          {startError}
        </p>
      )}
    </section>
  );
}
