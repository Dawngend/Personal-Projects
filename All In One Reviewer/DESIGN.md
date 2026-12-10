---
name: AndyHub Proof Garden
description: The shipped light design of the AndyHub study workspace.
colors:
  graphite: "#17151c"
  matrix-mist: "#e8eaf4"
  mist-paper: "#f6f6fb"
  mist-deep: "#d9dceb"
  mist-line: "#c5c9dc"
  primary: "#5a3e79"
  orchid-wash: "#ece6f3"
  signal-amber: "#e4a73d"
  amber-wash: "#f8efd9"
  vector-teal: "#237c78"
  teal-wash: "#e1efed"
  error-carmine: "#b8495b"
  carmine-wash: "#f6e6e9"
typography:
  display:
    fontFamily: '"Familjen Grotesk", sans-serif'
  body:
    fontFamily: '"Atkinson Hyperlegible Next", sans-serif'
  eyebrow:
    fontFamily: '"IBM Plex Mono", monospace'
    fontSize: "0.68rem"
    fontWeight: 600
    letterSpacing: "0.11em"
  deck-brief-input:
    fontFamily: '"Atkinson Hyperlegible Next", sans-serif'
    fontSize: "0.97rem"
    fontWeight: 500
rounded:
  square: "0px"
spacing:
  deck-card: "20px"
  library-grid-gap: "12px"
  deck-brief-input: "12px"
  study-choice: "15px"
components:
  generate-deck-button:
    backgroundColor: "{colors.primary}"
    textColor: white
  generate-deck-button-hover:
    backgroundColor: "{colors.graphite}"
    textColor: white
  start-due-button:
    backgroundColor: "{colors.graphite}"
    textColor: "{colors.mist-paper}"
  start-due-button-hover:
    backgroundColor: "{colors.primary}"
    textColor: "{colors.mist-paper}"
  deck-brief-input:
    backgroundColor: "{colors.mist-paper}"
    textColor: "{colors.graphite}"
    typography: "{typography.deck-brief-input}"
    rounded: "{rounded.square}"
    padding: "{spacing.deck-brief-input}"
  deck-card:
    backgroundColor: "rgba(246, 246, 251, 0.76)"
    padding: "{spacing.deck-card}"
  study-choice-hover:
    backgroundColor: "{colors.orchid-wash}"
    textColor: "{colors.graphite}"
    padding: "{spacing.study-choice}"
  study-choice-correct-marker:
    backgroundColor: "{colors.teal-wash}"
    textColor: "{colors.vector-teal}"
  study-choice-missed-marker:
    backgroundColor: "{colors.carmine-wash}"
    textColor: "{colors.error-carmine}"
---

# AndyHub Proof Garden

## Overview

Proof Garden is AndyHub's light study interface. Graphite type sits on a mist canvas with a faint orchid glow in the upper right. Tight display headings and compact mono labels distinguish the workspace, libraries, and study flows. The deck workshop puts the reasoning trace beside the form on wide screens and above it on narrower ones.

The base tokens and interaction CSS live in [`globals.css`](apps/web/app/globals.css). [`tailwind.config.ts`](apps/web/tailwind.config.ts) aliases these values rather than defining another palette or font stack. Surface-specific rules live in the corresponding component stylesheets.

## Colors

- **Orchid ink and orchid wash:** `primary` maps to `--orchid-ink` in the app. Orchid ink marks the wordmark accent, eyebrows, the Generate deck action, selected tiles, and the active trace step. Orchid wash fills selected tiles and the generation section.
- **Signal amber and amber wash:** signal amber draws the focus outline and marks learning segments in progress bars. Amber wash backs the mistakes section in a note.
- **Vector teal and teal wash:** teal marks mastered progress, source dots, completed trace steps, and correct choices. Teal wash fills correct choices and the active upload drop target.
- **Error carmine and carmine wash:** carmine marks errors and missed-choice markers; carmine wash fills missed choices.
- **Graphite and mist:** graphite is the default text color and the fill of the Start button. Matrix mist is the canvas, mist paper fills brief fields, mist deep backs the progress bar, and mist line separates panels, rows, and tags.

## Typography

- **Familjen Grotesk:** wordmark, display headings, and card titles. The workspace hero uses `clamp(3rem, 8vw, 6.4rem)`, line-height `0.88`, and tracking `-0.075em`; the workshop hero uses `clamp(3.1rem, 7vw, 5.9rem)`, `0.87`, and `-0.08em`.
- **Atkinson Hyperlegible Next:** the default body face and the face for brief-field values. Workspace intro copy is `1.18rem` with `1.5` line-height; brief-field values are `0.97rem` at weight `500`.
- **IBM Plex Mono:** eyebrows, compact navigation, tags, and trace metadata. The shared eyebrow is uppercase at `0.68rem`, weight `600`, with `0.11em` tracking. Brief labels are uppercase with `0.06em` tracking; their input values are not.

## Layout

- The workspace and notes library cap at `1120px`. Workspace deck cards auto-fit columns of at least `230px`; notes cards use `260px`. Both grids have a `12px` gap.
- The deck workshop caps at `1240px` with a `246px` trace column; the study session caps at `1180px` with a `250px` gutter. Both give the remaining width to the main column, with `20px` outer gutters at wide sizes.
- At **900px and below**, the source and chat panes in the module reviewer stack. At **820px and below**, the deck workshop and study session stack, their trace lists scroll horizontally and hide step descriptions, and the Generate deck button becomes full width.
- At **760px and below**, deck detail stacks its action, content, and composition grids. At **680px and below**, note detail stacks definition and formula rows.
- At **640px and below**, deck and note brief grids and their option grids become single-column. The module shelf puts the file size beneath the filename.
- At the same breakpoint, the generation gutter becomes single-column but keeps its horizontally scrollable four-column trace. Workspace outer gutters shrink to `14px`, the Today panel padding drops from `32px` to `24px`, and study answer feedback moves beneath the choice text.

## Elevation & Depth

Workspace cards rely on translucent paper surfaces and washes. The Today panel grades from mist paper to orchid wash; the trace gutter uses a vertical mist gradient. Checked question-style and note-depth tiles use an inset `3px` orchid stripe, and trace source dots and active steps have tinted halos. The note document and PDF preview canvas use drop shadows.

## Shapes

Deck brief inputs are square-cornered. Deck cards, resting choice rows, and tags have thin mist-line borders; the upload target uses a `1px` dashed outline, orchid at rest. Trace markers are circular.

## Components

- **Buttons:** Generate deck uses white on orchid, with `15px 20px` padding. On enabled hover it switches to graphite and lifts `2px`; disabled opacity is `0.6`. Start uses mist paper on graphite and switches to orchid on enabled hover. Choose files is a graphite outline that fills with graphite on enabled hover; while disabled it shows a wait cursor and `0.65` opacity.
- **Upload and selection:** the upload target has a translucent orchid-to-paper wash at rest and a teal border and teal wash during drag-over. Question-style and note-depth options use a mist border at rest and an orchid border, wash, and inset stripe when checked.
- **Study choices:** an enabled row hovers to orchid wash. Correct rows use teal borders and a teal wash, numeral, and “Correct” label. Missed rows use carmine borders and a carmine wash, numeral, and “Missed” label, with struck-through choice text. Other locked rows are dimmed.
- **Keyboard focus:** the global `:focus-visible` rule draws a `3px` solid signal-amber outline with a `3px` offset. The deck module checkboxes and option radios are positioned with `opacity: 0`; their card styles document selection, not a separate visible focus ring on the label.
- **Reduced motion:** under `prefers-reduced-motion: reduce`, CSS sets animation and transition durations to `0.01ms !important`, limits animation to one iteration, and sets scrolling to `auto` on elements and their `::before`/`::after` pseudo-elements. The generation trace also checks the preference before animating its opacity and horizontal offset.

## Do's and Don'ts

- **Do** keep state labels alongside color. The current correct and missed marker combinations measure `4.21:1` and `4.20:1`, below `4.5:1` for normal text. They are documented as shipped, not as approved contrast pairs for new text.
- **Don't** assume the existing amber focus outline passes against every surface. Its raw color contrast is `1.97:1` against mist paper and `1.77:1` against matrix mist; check the actual adjacent colors when adding a control.
