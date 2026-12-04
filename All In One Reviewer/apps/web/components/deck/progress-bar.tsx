import type { DeckProgress } from "@/lib/contracts";
import styles from "./progress-bar.module.css";

/** Sum the progress of several decks; decks from an older API have no progress and add nothing. */
export function addProgress(progresses: (DeckProgress | undefined)[]): DeckProgress {
  const total = { new: 0, learning: 0, mastered: 0, due: 0 };
  for (const progress of progresses) {
    if (!progress) continue;
    total.new += progress.new;
    total.learning += progress.learning;
    total.mastered += progress.mastered;
    total.due += progress.due;
  }
  return total;
}

export function ProgressBar({ progress }: { progress: DeckProgress }) {
  return (
    <figure className={styles.progress}>
      <ul aria-hidden="true">
        <li className={styles.new} style={{ flexGrow: progress.new }} />
        <li className={styles.learning} style={{ flexGrow: progress.learning }} />
        <li className={styles.mastered} style={{ flexGrow: progress.mastered }} />
      </ul>
      <figcaption>
        {progress.new} new · {progress.learning} learning · {progress.mastered} mastered
      </figcaption>
    </figure>
  );
}
