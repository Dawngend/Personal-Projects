import { useId, useState, type CSSProperties } from "react";
import styles from "./study-material-preview.module.css";

export function StudyMaterialPreview() {
  const rangeId = useId();
  const [position, setPosition] = useState(50);
  const sourceOnly = position === 0;
  const noteOnly = position === 100;
  // The range thumb travels between its half-width (22px) and the opposite inset.
  const split =
    sourceOnly || noteOnly ? `${position}%` : `calc(${position}% + ${(50 - position) * 0.44}px)`;

  return (
    <details className={styles.preview}>
      <summary>See a study example</summary>
      <div className={styles.body}>
        <h3>Precision and recall</h3>
        <p>A worked example of study formats, separate from your uploads.</p>
        <div
          role="group"
          aria-label="Source slide and reviewer note"
          style={{ "--split": split } as CSSProperties}
        >
          <label htmlFor={rangeId} className={styles.rangeLabel}>
            Compare the source slide and reviewer note
          </label>
          <div className={styles.panels}>
            <div className={styles.source} aria-hidden={noteOnly}>
              <div>
                <h4>Before: Source slide</h4>
                <p>8 true positives, 2 false positives, 4 false negatives.</p>
              </div>
            </div>
            <div className={styles.note} aria-hidden={sourceOnly}>
              <div>
                <h4>After: Reviewer note</h4>
                <p>Precision = 8 / (8 + 2) = 80%. Recall = 8 / (8 + 4) ≈ 66.7%.</p>
              </div>
            </div>
            {!sourceOnly && !noteOnly && <div className={styles.divider} aria-hidden="true" />}
          </div>
          <input
            className={styles.range}
            id={rangeId}
            type="range"
            min={0}
            max={100}
            value={position}
            aria-valuetext={
              sourceOnly ? "Source slide" : noteOnly ? "Reviewer note" : `${position}% reviewer note`
            }
            onChange={(event) => setPosition(event.currentTarget.valueAsNumber)}
          />
          <div className={styles.actions}>
            <button type="button" onClick={() => setPosition(0)}>
              Show source slide
            </button>
            <button type="button" onClick={() => setPosition(100)}>
              Show reviewer note
            </button>
          </div>
        </div>
        <ul className={styles.formats} aria-label="Study formats" role="list">
          <li>
            <h4>Reviewer note</h4>
            <p>Precision checks flagged items; recall checks actual positives.</p>
          </li>
          <li>
            <h4>Practice question</h4>
            <p>Which measure drops when the model misses more positives?</p>
            <p>
              <strong>Answer:</strong> Recall.
            </p>
          </li>
          <li>
            <h4>Flashcard</h4>
            <p>What is the denominator for precision?</p>
            <p>
              <strong>Answer:</strong> All predicted positives (true positives + false positives).
            </p>
          </li>
        </ul>
      </div>
    </details>
  );
}
