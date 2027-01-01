"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import type { SearchResult } from "@/lib/contracts";
import styles from "./search.module.css";

function commitTerm(value: string) {
  const term = value.trim();
  if (term === (new URLSearchParams(window.location.search).get("q") ?? "")) return;
  // Replace, so Back leaves the search instead of stepping through half-typed words.
  window.history.replaceState(null, "", term ? `?${new URLSearchParams({ q: term })}` : "/search");
}

export function SearchPanel() {
  const term = (useSearchParams().get("q") ?? "").trim();
  const [draft, setDraft] = useState(term);
  const timer = useRef<number | undefined>(undefined);
  const typed = draft.trim();
  const ready = typed === term;
  const longEnough = /^.{2}/su.test(typed);
  const search = useQuery({
    queryKey: ["search", term],
    queryFn: ({ signal }) => api.search(term, signal),
    enabled: ready && longEnough,
    retry: false,
  });

  useEffect(() => {
    function restoreTerm() {
      window.clearTimeout(timer.current);
      setDraft(new URLSearchParams(window.location.search).get("q") ?? "");
    }
    window.addEventListener("popstate", restoreTerm);
    return () => {
      window.clearTimeout(timer.current);
      window.removeEventListener("popstate", restoreTerm);
    };
  }, []);

  const results = search.data;
  const searching = longEnough && (!ready || search.isPending);

  return (
    <>
      <form
        role="search"
        className={styles.field}
        onSubmit={(event) => {
          event.preventDefault();
          window.clearTimeout(timer.current);
          commitTerm(draft);
        }}
      >
        <label htmlFor="search-term">Search term</label>
        <input
          id="search-term"
          name="q"
          type="search"
          value={draft}
          autoFocus
          onChange={(event) => {
            const value = event.target.value;
            setDraft(value);
            window.clearTimeout(timer.current);
            timer.current = window.setTimeout(() => commitTerm(value), 250);
          }}
        />
      </form>
      {!longEnough ? (
        <p role="status">Type at least two characters to search.</p>
      ) : searching ? (
        <p role="status">Searching notes and cards…</p>
      ) : search.isError ? (
        <p role="alert" className={styles.error}>
          Search is unavailable. Try again in a moment.
        </p>
      ) : results && (results.notes.length || results.cards.length) ? (
        <div className={styles.results}>
          <ResultGroup title="Notes" items={results.notes} />
          <ResultGroup title="Cards" items={results.cards} />
        </div>
      ) : (
        <p role="status">No notes or cards match. Try a different term.</p>
      )}
    </>
  );
}

function ResultGroup({
  title,
  items,
}: {
  title: string;
  items: (SearchResult & { deckId?: number })[];
}) {
  return (
    <section aria-label={title}>
      <h2>{title}</h2>
      {items.length === 0 ? (
        <p>No matching {title.toLowerCase()}.</p>
      ) : (
        <ul>
          {items.map((item) => (
            <li key={item.id}>
              <Link href={item.deckId === undefined ? `/notes/${item.id}` : `/decks/${item.deckId}`}>
                <h3>{item.title}</h3>
                <p className={styles.subject}>{item.subject}</p>
                <p>{item.snippet}</p>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
