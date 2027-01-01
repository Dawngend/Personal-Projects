import Link from "next/link";
import { Suspense } from "react";
import { SearchPanel } from "./search-panel";
import styles from "./search.module.css";

export const metadata = { title: "Search | AndyHub" };

export default function SearchPage() {
  return (
    <main className={styles.page}>
      <header className={styles.header}>
        <Link href="/" aria-label="AndyHub study workspace">
          Andy<span>Hub</span>
        </Link>
      </header>
      <h1>Search notes and cards</h1>
      <Suspense fallback={<p role="status">Loading search…</p>}>
        <SearchPanel />
      </Suspense>
    </main>
  );
}
