---
name: Filing Analyst
description: The marked-up filing. Verified, cited answers set like an analyst's annotated 10-K.
colors:
  desk: "#e7eaee"
  desk-2: "#dde1e6"
  sheet: "#ffffff"
  ink: "#141a23"
  ink-2: "#3c4654"
  ink-3: "#566170"
  rule: "#d5dae1"
  rule-strong: "#a9b2bd"
  marker: "#ffe24d"
  marker-soft: "#fff4b8"
  tick: "#146c45"
  tick-soft: "#e2f1e9"
  strike: "#b02a1f"
  strike-soft: "#fbe9e7"
  note: "#2443a3"
  note-soft: "#e6ecfb"
  caution: "#7a4f00"
  caution-soft: "#fbf0d6"
typography:
  page-title:
    fontFamily: "Public Sans, ui-sans-serif, system-ui, sans-serif"
    fontSize: "1.75rem"
    fontWeight: 700
    lineHeight: 1.15
    letterSpacing: "-0.02em"
  sheet-heading:
    fontFamily: "Public Sans, ui-sans-serif, system-ui, sans-serif"
    fontSize: "1.0625rem"
    fontWeight: 700
    letterSpacing: "-0.01em"
  answer:
    fontFamily: "Source Serif 4, Georgia, serif"
    fontSize: "1.0625rem"
    lineHeight: 1.7
  body:
    fontFamily: "Public Sans, ui-sans-serif, system-ui, sans-serif"
    fontSize: "0.875rem"
    lineHeight: 1.5
    fontFeature: "\"tnum\" 1, \"lnum\" 1"
  label:
    fontFamily: "Public Sans, ui-sans-serif, system-ui, sans-serif"
    fontSize: "0.75rem"
    fontWeight: 600
  code:
    fontFamily: "JetBrains Mono, ui-monospace, monospace"
    fontSize: "0.75rem"
rounded:
  cite: "3px"
  control: "6px"
  sheet: "8px"
spacing:
  sheet-x: "28px"
  sheet-y: "24px"
  gap: "24px"
components:
  button-primary:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.sheet}"
    rounded: "{rounded.control}"
    height: "40px"
    padding: "0 16px"
  button-secondary:
    backgroundColor: "{colors.sheet}"
    textColor: "{colors.ink}"
    rounded: "{rounded.control}"
    height: "40px"
  button-approve:
    backgroundColor: "{colors.tick}"
    textColor: "{colors.sheet}"
    rounded: "{rounded.control}"
  citation:
    backgroundColor: "{colors.sheet}"
    textColor: "{colors.ink-2}"
    rounded: "{rounded.cite}"
  citation-hover:
    backgroundColor: "{colors.marker}"
    textColor: "{colors.ink}"
  citation-note:
    backgroundColor: "{colors.note-soft}"
    textColor: "{colors.note}"
    rounded: "{rounded.cite}"
  sheet:
    backgroundColor: "{colors.sheet}"
    rounded: "{rounded.sheet}"
  input:
    backgroundColor: "{colors.sheet}"
    textColor: "{colors.ink}"
    rounded: "{rounded.control}"
---

# Filing Analyst design system

## Overview

**North star: the marked-up filing.**
- Every answer is a white sheet on a cool desk.
- The question is the sheet's heading. The answer is set like filing text, with footnote-style citations.
- Beside it, the agent's working papers.
- The interface is a calm, familiar product UI. The character lives in a few precise inks, each with exactly one job.

Tokens live in `frontend/src/app/globals.css` (`@theme`). Primitives are in `frontend/src/components/ui.tsx`.

## Colors

Restrained: neutrals plus four job-bound inks. The scene is daylight office work next to spreadsheets, so the UI is light.

- **Desk / sheet / ink / rule.** Cool grey desk (`desk`), white sheets, near-black ink. `ink-2` is for secondary text, `ink-3` for tertiary (≥ 4.5:1 on white).
- **Marker (`marker`) is reserved for evidence:**
  - a cited span in a source
  - a looked-up figure
  - the step in progress
  - text selection

  Never use it for decoration or for a call to action.
- **Tick (`tick`):** verified, approve, success.
- **Strike (`strike`):** removed claims (struck through), errors, destructive actions.
- **Note (`note`):** the team's private material (team-note citations, memories, approvals) and the focus ring.
- **Caution (`caution`):** abstentions and flags (possible injection, processing).

## Typography

Three self-hosted faces via `next/font`:
- **Public Sans:** UI, headings, data. Tabular lining numerals are on globally.
- **Source Serif 4:** answer prose, source passages, memories, example questions. This is the "document" voice.
- **JetBrains Mono:** tool names, arguments, calculations and accession numbers only.

The scale is fixed rem with a tight ratio:

| Role | Size | Weight |
|---|---|---|
| Page title | 1.75rem | 700 |
| Sheet heading | 1.0625rem | 700 |
| Answer | 1.0625rem / 1.7 | regular |
| Body | 0.875rem | regular |
| Labels | 0.75rem | 600 |

No eyebrows or kickers.

## Layout

- **Desktop:** a 15rem rail (wordmark, main nav, conversations when on Chat, notifications, the "Working as team" block, sign out), then content.
- **Chat:** answer sheets in the flexible column (prose capped at 68ch). A sticky 20–24rem column holds the working papers, or the source when a citation is open. The ask box docks at the bottom.
- **Below `lg`:** the rail becomes a top bar with horizontally scrolling nav, and conversations move behind a toggle.
- **Spacing:** 24px between sheets. Sheets are padded 20–28px horizontally and 20–24px vertically.

## Elevation & Depth

Two shadows:
- `shadow-sheet`: paper resting on the desk.
- `shadow-lift`: floating things such as the ask box, popovers and the login specimen.

There are no other depth devices.

## Shapes

- 8px sheets, 6px controls, 3px citation marks.
- 1px rules (`rule`) separate rows. Inputs and secondary buttons use `rule-strong`.
- The marker has slightly uneven ends (a gradient-trimmed highlight), like a real pen stroke.

## Components

- **Sheet:** the one container. Never nest sheets.
- **Citation mark:** a raised footnote numeral with a hairline border. Hover fills it with marker. Team-note citations are note-blue with a note icon. The accessible name is "Open source N".
- **Verification line:** under every answer: "N of M claims verified against sources", team-note count, source count.
- **Abstention:** an icon, a human title (from `lib/outcomes.ts`), the message and the raw reason. Calm, never error-red.
- **Working papers:** a vertical timeline of lucide icons in the state colours. The step in progress gets a marker-soft sweep. Removed claims are struck in red pencil.
- **Source panel:** the passage in serif with the cited span swept in marker, or the XBRL fact as a big marked figure plus a statement-style table.
- **Buttons:** primary (ink), secondary (outlined), ghost, danger (strike outline), approve (tick).

## Do's and Don'ts

- **Do** keep marker for evidence only. If something isn't a source, a figure or the live step, it isn't yellow.
- **Do** use the serif for anything that is document text, and the sans for everything that operates.
- **Do** show the team identity wherever private data appears.
- **Don't** use emoji or unicode glyphs as icons. Use lucide, one stroke weight.
- **Don't** use monospace for anything but code, identifiers and calculations.
- **Don't** use gradients, glass or glow. The only gradients are the marker stroke and the loading scan.
