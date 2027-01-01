"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMutation, useQuery } from "@tanstack/react-query";
import { TodayPanel, isBehind } from "@/components/deck/today-panel";
import { api } from "@/lib/api";
import type { DeckSummary } from "@/lib/contracts";
import styles from "./today-screen.module.css";

const NEW_DECK_LIMIT = 5;

/** Newest decks first, so this term's subjects come before finished ones. */
export function decksWithNewCards(decks: DeckSummary[]) {
  return decks
    .filter((deck) => (deck.progress?.new ?? 0) > 0)
    .sort((a, b) => b.id - a.id)
    .slice(0, NEW_DECK_LIMIT);
}

/** The one thing to do when nothing is due. */
export function nextStep(decks: DeckSummary[] | undefined) {
  if (!decks) return { href: "/decks", label: "Open your decks" };
  const [firstNew] = decksWithNewCards(decks);
  if (firstNew)
    return { href: `/decks/${firstNew.id}`, label: `Learn new cards in ${firstNew.name}` };
  if (decks.length === 0) return { href: "/decks/new", label: "Upload your first material" };
  return { href: "/decks", label: "Practise any deck" };
}

function NewCards({ decks }: { decks: DeckSummary[] }) {
  if (decks.length === 0) return null;
  return (
    <section className={styles.newCards} aria-labelledby="new-cards-title">
      <h2 id="new-cards-title">New cards to learn</h2>
      <ul>
        {decks.map((deck) => (
          <li key={deck.id}>
            <Link href={`/decks/${deck.id}`}>
              <strong>{deck.name}</strong>
              <small>
                {deck.subject} · {deck.progress?.new} new
              </small>
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}

type TodayViewProps = Omit<Parameters<typeof TodayPanel>[0], "nextStep"> & {
  decks: DeckSummary[] | undefined;
};

export function TodayView({ decks, ...panel }: TodayViewProps) {
  // Offer no new cards until we know which decks are behind.
  const behindIds = new Set(panel.today.data?.decks.filter(isBehind).map((deck) => deck.deckId));
  const decksToLearn = panel.today.data
    ? (decks ?? []).filter((deck) => !behindIds.has(deck.id))
    : [];
  return (
    <main className={styles.page}>
      <header className={styles.header}>
        <Link className={styles.wordmark} href="/" aria-label="AndyHub study workspace">
          Andy<span>Hub</span>
        </Link>
      </header>
      <TodayPanel {...panel} nextStep={nextStep(decks)} />
      <NewCards decks={decksWithNewCards(decksToLearn)} />
    </main>
  );
}

export function TodayScreen() {
  const router = useRouter();
  const decks = useQuery({ queryKey: ["decks"], queryFn: api.listDecks });
  const today = useQuery({ queryKey: ["today"], queryFn: api.getToday });
  const startDue = useMutation({
    mutationFn: (deckId: number) => api.startSession(deckId, "due"),
    onSuccess: (session) => router.push(`/study/${session.id}`),
  });
  return (
    <TodayView
      decks={decks.data}
      today={today}
      onStart={startDue.mutate}
      starting={startDue.isPending}
      startError={startDue.error?.message ?? null}
    />
  );
}
