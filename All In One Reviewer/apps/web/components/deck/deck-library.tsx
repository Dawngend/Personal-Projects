"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { addProgress, ProgressBar } from "./progress-bar";
import styles from "./deck-library.module.css";

export function DeckLibrary() {
  const decks = useQuery({ queryKey: ["decks"], queryFn: api.listDecks });
  const grouped = (decks.data ?? []).reduce<Record<string, typeof decks.data>>((groups, deck) => {
    (groups[deck.subject] ??= []).push(deck);
    return groups;
  }, {});

  return (
    <main className={styles.workspace}>
      <header className={styles.topline}>
        <Link className={styles.wordmark} href="/" aria-label="AndyHub study workspace">
          Andy<span>Hub</span>
        </Link>
      </header>
      <section className={styles.library} aria-labelledby="library-title">
        <div className={styles.libraryHead}>
          <div>
            <p className={styles.kicker}>Library · grouped by subject</p>
            <h1 id="library-title">Decks</h1>
          </div>
          <span className={styles.mono}>{decks.data?.length ?? 0} decks</span>
        </div>
        {decks.isLoading && <p className={styles.state}>Reading the deck library…</p>}
        {decks.isError && (
          <p className={styles.error}>
            The API could not load your decks. Check that the FastAPI service is reachable.
          </p>
        )}
        {!decks.isLoading && !decks.isError && decks.data?.length === 0 && (
          <div className={styles.empty}>
            <span aria-hidden="true">✣</span>
            <h2>No decks yet</h2>
            <p>
              Upload PDFs or slide decks, choose a question style, and generate your first reviewer.
            </p>
            <Link href="/decks/new">Start with materials</Link>
          </div>
        )}
        {Object.entries(grouped).map(([subject, subjectDecks]) => (
          <div className={styles.subject} key={subject}>
            <h2>{subject}</h2>
            {subjectDecks && (
              <ProgressBar progress={addProgress(subjectDecks.map((deck) => deck.progress))} />
            )}
            <div className={styles.deckGrid}>
              {subjectDecks?.map((deck) => (
                <article className={styles.deck} key={deck.id}>
                  <p className={styles.mono}>DECK {String(deck.id).padStart(3, "0")}</p>
                  <h3>
                    <Link href={`/decks/${deck.id}`}>{deck.name}</Link>
                  </h3>
                  <p>
                    {deck.cardCount} cards · {deck.totalMisses} missed on latest review
                  </p>
                  {deck.progress && <ProgressBar progress={deck.progress} />}
                  <div>
                    {Object.entries(deck.questionTypes)
                      .filter(([, count]) => count)
                      .map(([type, count]) => (
                        <span key={type}>
                          {type.replace("_", " ")} {count}
                        </span>
                      ))}
                  </div>
                </article>
              ))}
            </div>
          </div>
        ))}
      </section>
    </main>
  );
}
