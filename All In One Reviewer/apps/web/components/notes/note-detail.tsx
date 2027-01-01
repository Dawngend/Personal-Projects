"use client";

import Link from "next/link";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";
import type { NoteContent } from "@/lib/contracts";
import { MathText } from "./math-text";
import { promptOwnerKeyForDelete } from "./owner-key-prompt";
import styles from "./note-detail.module.css";

function splitNoteBlocks(text: string) {
  const blocks: { kind: "text" | "code"; source: string }[] = [];
  const openingFence = /^ {0,3}(`{3,}|~{3,})[^\r\n]*(?:\r?\n|$)/gm;
  let cursor = 0;

  for (let opening = openingFence.exec(text); opening; opening = openingFence.exec(text)) {
    if (opening.index > cursor) {
      blocks.push({ kind: "text", source: text.slice(cursor, opening.index) });
    }

    const fence = opening[1];
    const closingFence = new RegExp(
      `^ {0,3}${fence[0]}{${fence.length},}[\\t ]*(?:\\r?\\n|$)`,
      "gm",
    );
    closingFence.lastIndex = openingFence.lastIndex;
    const closing = closingFence.exec(text);
    blocks.push({
      kind: "code",
      source: text.slice(openingFence.lastIndex, closing?.index ?? text.length),
    });
    cursor = closing ? closingFence.lastIndex : text.length;
    openingFence.lastIndex = cursor;
  }

  if (cursor < text.length) blocks.push({ kind: "text", source: text.slice(cursor) });
  return blocks;
}

function NoteText({ children }: { children: string }) {
  return (
    <>
      {splitNoteBlocks(children).map((block, index) =>
        block.kind === "code" ? (
          <pre className={styles.codeBlock} key={index}>
            <code>{block.source}</code>
          </pre>
        ) : (
          <MathText key={index}>{block.source}</MathText>
        ),
      )}
    </>
  );
}

// A note this long is hard to scan without a table of contents.
const CONTENTS_MIN_SECTIONS = 3;

/** The id and heading of every top-level part of a note, in page order. */
export function noteContents(content: NoteContent) {
  const parts = content.sections.map((section, index) => ({
    id: `section-${index + 1}`,
    label: section.heading,
  }));
  if (content.cramSheet.length > 0) parts.push({ id: "cram-sheet", label: "Cram sheet" });
  if (content.formulaSheet.length > 0) parts.push({ id: "formula-sheet", label: "Formula sheet" });
  if (content.selfCheck.length > 0) parts.push({ id: "self-check", label: "Self-check" });
  return parts;
}

function ContentsList({ parts }: { parts: ReturnType<typeof noteContents> }) {
  return (
    <ol className={styles.contentsList}>
      {parts.map((part) => (
        <li key={part.id}>
          <a href={`#${part.id}`}>
            <MathText>{part.label}</MathText>
          </a>
        </li>
      ))}
    </ol>
  );
}

/** At the side on a wide screen, a closed list above the note on a narrow one. */
export function NoteContents({ content }: { content: NoteContent }) {
  if (content.sections.length < CONTENTS_MIN_SECTIONS) return null;
  const parts = noteContents(content);
  return (
    <>
      <details className={`${styles.contentsTop} ${styles.screenOnly}`}>
        <summary>Contents</summary>
        <ContentsList parts={parts} />
      </details>
      <nav className={`${styles.contentsSide} ${styles.screenOnly}`} aria-label="Contents">
        <p className={styles.sectionNumber}>Contents</p>
        <ContentsList parts={parts} />
      </nav>
    </>
  );
}

export function NoteDetailView({ noteId }: { noteId: number }) {
  const router = useRouter();
  const note = useQuery({
    queryKey: ["note", noteId],
    queryFn: () => api.getNote(noteId),
    retry: false,
  });
  const remove = useMutation({
    mutationFn: (ownerKey: string) => api.deleteNote(noteId, ownerKey),
    onSuccess: () => router.push("/notes"),
  });

  if (note.isLoading) return <main className={styles.state}>Reading generated notes…</main>;
  if (note.isError || !note.data)
    return (
      <main className={styles.state}>
        <p className="eyebrow">Notes unavailable</p>
        <h1>Andy could not read these notes.</h1>
        <button type="button" onClick={() => void note.refetch()}>
          Retry loading
        </button>
        <Link href="/notes">Return to notes</Link>
      </main>
    );

  const data = note.data;
  const hasContents = data.content.sections.length >= CONTENTS_MIN_SECTIONS;
  return (
    <main className={`${styles.page} ${hasContents ? styles.withContents : ""}`}>
      <header className={`${styles.header} ${styles.screenOnly}`}>
        <Link href="/" className={styles.wordmark}>
          Andy<span>Hub</span>
        </Link>
        <nav aria-label="Note actions">
          <Link href="/notes">← Notes library</Link>
          <button type="button" onClick={() => window.print()}>
            Print
          </button>
          <button
            type="button"
            className={styles.delete}
            onClick={() => {
              const ownerKey = promptOwnerKeyForDelete(data.title);
              if (ownerKey) remove.mutate(ownerKey);
            }}
            disabled={remove.isPending}
          >
            Delete
          </button>
        </nav>
      </header>
      {remove.isError && (
        <p className={`${styles.error} ${styles.screenOnly}`} role="alert">
          {remove.error.message}
        </p>
      )}
      <NoteContents content={data.content} />
      <article className={styles.document}>
        <header className={styles.titleBlock}>
          <p className={styles.subject}>{data.subject} · generated notes</p>
          <h1>
            <MathText>{data.title}</MathText>
          </h1>
          <p>
            Built from {data.moduleIds.length} source module{data.moduleIds.length === 1 ? "" : "s"}
            . Updated {data.updatedAt.slice(0, 10)}.
          </p>
        </header>

        {data.content.sections.map((section, index) => (
          <section
            className={styles.section}
            id={`section-${index + 1}`}
            key={`${section.heading}-${index}`}
          >
            <p className={styles.sectionNumber}>Section {String(index + 1).padStart(2, "0")}</p>
            <h2>
              <MathText>{section.heading}</MathText>
            </h2>
            <div className={styles.summary}>
              <NoteText>{section.summary}</NoteText>
            </div>
            {section.memoryAids.length > 0 && (
              <div className={styles.memoryAids}>
                {section.memoryAids.map((aid, aidIndex) => (
                  <aside className={styles.memoryAid} key={`${aid.label}-${aidIndex}`}>
                    <p className={styles.memoryLabel}>Memory aid · {aid.label}</p>
                    <div className={styles.memoryText}>
                      <NoteText>{aid.text}</NoteText>
                    </div>
                  </aside>
                ))}
              </div>
            )}
            {section.comparisons.map((comparison, comparisonIndex) => (
              <div className={styles.block} key={`${comparison.title}-${comparisonIndex}`}>
                <h3>{comparison.title}</h3>
                <div className={styles.tableScroll}>
                  <table className={styles.comparisonTable}>
                    <thead>
                      <tr>
                        {comparison.columns.map((column, columnIndex) => (
                          <th scope="col" key={`${column}-${columnIndex}`}>
                            <NoteText>{column}</NoteText>
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {comparison.rows.map((row, rowIndex) => (
                        <tr key={`${row[0]}-${rowIndex}`}>
                          {row.map((cell, cellIndex) =>
                            cellIndex === 0 ? (
                              <th scope="row" key={cellIndex}>
                                <NoteText>{cell}</NoteText>
                              </th>
                            ) : (
                              <td key={cellIndex}>
                                <NoteText>{cell}</NoteText>
                              </td>
                            ),
                          )}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            ))}
            {section.keyTerms.length > 0 && (
              <div className={styles.block}>
                <h3>Key terms</h3>
                <dl className={styles.definitionGrid}>
                  {section.keyTerms.map((item) => (
                    <div key={item.term}>
                      <dt>
                        <MathText>{item.term}</MathText>
                      </dt>
                      <dd>
                        <NoteText>{item.definition}</NoteText>
                      </dd>
                    </div>
                  ))}
                </dl>
              </div>
            )}
            {section.properties.length > 0 && (
              <div className={styles.theorem}>
                <h3>Properties and principles</h3>
                {section.properties.map((item) => (
                  <div key={item.name}>
                    <strong>
                      <MathText>{item.name}</MathText>
                    </strong>
                    <NoteText>{item.statement}</NoteText>
                  </div>
                ))}
              </div>
            )}
            {section.workedExamples.length > 0 && (
              <div className={styles.block}>
                <h3>Worked examples</h3>
                {section.workedExamples.map((example, exampleIndex) => (
                  <article
                    className={styles.workedExample}
                    key={`${example.problem}-${exampleIndex}`}
                  >
                    <p className={styles.exampleLabel}>Example {exampleIndex + 1}</p>
                    <NoteText>{example.problem}</NoteText>
                    <ol>
                      {example.steps.map((step, stepIndex) => (
                        <li key={`${step}-${stepIndex}`}>
                          <NoteText>{step}</NoteText>
                        </li>
                      ))}
                    </ol>
                    <div className={styles.answer}>
                      <strong>Answer</strong>
                      <NoteText>{example.answer}</NoteText>
                    </div>
                  </article>
                ))}
              </div>
            )}
            {section.commonMistakes.length > 0 && (
              <aside className={styles.mistakes}>
                <h3>Common mistakes</h3>
                <ul>
                  {section.commonMistakes.map((mistake) => (
                    <li key={mistake}>
                      <NoteText>{mistake}</NoteText>
                    </li>
                  ))}
                </ul>
              </aside>
            )}
            {section.sourceRefs.length > 0 && (
              <p className={styles.sources}>Sources: {section.sourceRefs.join(" · ")}</p>
            )}
          </section>
        ))}

        {data.content.cramSheet.length > 0 && (
          <section className={`${styles.section} ${styles.cramSheet}`} id="cram-sheet">
            <p className={styles.sectionNumber}>Last look</p>
            <h2>Cram sheet</h2>
            <dl className={styles.definitionGrid}>
              {data.content.cramSheet.map((item, itemIndex) => (
                <div key={`${item.topic}-${itemIndex}`}>
                  <dt>
                    <MathText>{item.topic}</MathText>
                  </dt>
                  <dd>
                    <NoteText>{item.remember}</NoteText>
                  </dd>
                </div>
              ))}
            </dl>
          </section>
        )}

        {data.content.formulaSheet.length > 0 && (
          <section className={styles.section} id="formula-sheet">
            <p className={styles.sectionNumber}>Reference</p>
            <h2>Formula sheet</h2>
            <div className={styles.formulaTable}>
              {data.content.formulaSheet.map((formula) => (
                <div className={styles.formulaRow} key={formula.name}>
                  <strong>
                    <MathText>{formula.name}</MathText>
                  </strong>
                  <MathText mathOnly>{formula.expression}</MathText>
                  <div className={styles.formulaUsage}>
                    <NoteText>{formula.whenToUse}</NoteText>
                  </div>
                </div>
              ))}
            </div>
          </section>
        )}

        {data.content.selfCheck.length > 0 && (
          <section className={`${styles.section} ${styles.selfCheck}`} id="self-check">
            <p className={styles.sectionNumber}>Review</p>
            <h2>Self-check</h2>
            <ol>
              {data.content.selfCheck.map((item) => (
                <li key={item.question}>
                  <strong>
                    <MathText>{item.question}</MathText>
                  </strong>
                  <div className={styles.selfCheckAnswer}>
                    <NoteText>{item.answer}</NoteText>
                  </div>
                </li>
              ))}
            </ol>
          </section>
        )}
      </article>
    </main>
  );
}
