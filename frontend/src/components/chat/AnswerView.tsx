"use client";

import { CircleCheck, FileQuestion, NotebookPen } from "lucide-react";
import { SafeMarkdown } from "@/components/SafeMarkdown";

import { Feedback } from "@/components/chat/Feedback";
import { citationRefs } from "@/lib/citations";
import { outcome } from "@/lib/outcomes";
import type { Answer, EvidenceRef } from "@/lib/types";

// [1] and [2 · Team note] markers, as rendered by the backend from verified claims
const MARKER = /\[(\d+)( · Team note)?\]/g;

function Abstained({ answer }: { answer: Answer }) {
  const o = outcome(answer.abstain_reason);
  return (
    <div role="status" className="flex gap-3">
      <FileQuestion size={20} strokeWidth={1.8} aria-hidden="true" className="mt-0.5 shrink-0 text-caution" />
      <div className="min-w-0">
        <p className="font-semibold text-ink">{o.title}</p>
        <div className="mt-1 max-w-[68ch] text-[15px] leading-relaxed text-ink-2">
          <SafeMarkdown>{answer.answer_markdown || o.text}</SafeMarkdown>
        </div>
        {answer.abstain_reason && <p className="mt-2 text-xs text-ink-3">Reason: {answer.abstain_reason}</p>}
      </div>
    </div>
  );
}

/** The verified answer, set as filing text, with footnote-style citations and its audit line. */
export function AnswerView({ answer, onCite, runId }: { answer: Answer; onCite: (ref: EvidenceRef) => void; runId?: string | null }) {
  if (answer.abstained)
    return (
      <div>
        <Abstained answer={answer} />
        {runId && <Feedback runId={runId} />}
      </div>
    );
  const refs = citationRefs(answer);
  const verified = answer.claims.filter((c) => c.verified).length;
  const notes = answer.claims.filter((c) => c.unverified_note).length;
  // the backend appends "**Sources**" then one "[n] label" line per source: set them as footnotes
  const [body, sourcesBlock = ""] = answer.answer_markdown.split(/\n*\*\*Sources\*\*\n/);
  const footnotes = sourcesBlock
    .split("\n")
    .map((line) => line.match(/^\[(\d+)\]\s*(.*)$/))
    .filter((m): m is RegExpMatchArray => !!m);
  const markdown = body.replace(MARKER, (_, n, note) => `[${n}${note ?? ""}](#cite-${n})`);
  return (
    <div>
      <div className="filing-prose">
        <SafeMarkdown
          components={{
            a: ({ href, children }) => {
              const n = href?.startsWith("#cite-") ? Number(href.slice(6)) : NaN;
              const ref = refs[n - 1];
              if (!ref) return <span>{children}</span>;
              const isNote = ref.kind === "chunk" && ref.source_kind === "team_note";
              return (
                <button
                  type="button"
                  onClick={() => onCite(ref)}
                  aria-label={`Open source ${n}${isNote ? " (team note)" : ""}`}
                  className={`mx-0.5 inline-flex -translate-y-[0.35em] items-center gap-0.5 rounded-[3px] border px-1 align-baseline font-sans text-[11px] font-bold leading-[1.35] transition-colors duration-150 ${
                    isNote
                      ? "border-note/35 bg-note-soft text-note hover:border-note hover:bg-note hover:text-white"
                      : "border-rule-strong bg-sheet text-ink-2 hover:border-ink hover:bg-marker hover:text-ink"
                  }`}
                >
                  {isNote && <NotebookPen size={10} strokeWidth={2.4} aria-hidden="true" />}
                  {n}
                </button>
              );
            },
          }}
        >
          {markdown}
        </SafeMarkdown>
      </div>
      {footnotes.length > 0 && (
        <div className="mt-5">
          <h3 className="text-xs font-semibold text-ink-3">Sources</h3>
          <ol className="mt-1.5 space-y-1 text-[13px] leading-snug text-ink-2">
            {footnotes.map(([, n, label]) => {
              const ref = refs[Number(n) - 1];
              return (
                <li key={n} className="flex gap-2">
                  {ref ? (
                    <button
                      type="button"
                      onClick={() => onCite(ref)}
                      className="min-w-0 text-left [overflow-wrap:anywhere] hover:text-ink hover:underline"
                    >
                      <span className="mr-1.5 font-bold text-ink">{n}</span>
                      {label}
                    </button>
                  ) : (
                    <span className="min-w-0 [overflow-wrap:anywhere]">
                      <span className="mr-1.5 font-bold text-ink">{n}</span>
                      {label}
                    </span>
                  )}
                </li>
              );
            })}
          </ol>
        </div>
      )}
      {answer.claims.length > 0 && (
        <p className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-rule pt-3 text-xs font-semibold text-ink-3">
          <span className="inline-flex items-center gap-1.5 text-tick">
            <CircleCheck size={14} strokeWidth={2.2} aria-hidden="true" />
            {verified} of {answer.claims.length} claim{answer.claims.length === 1 ? "" : "s"} verified against sources
          </span>
          {notes > 0 && (
            <span className="inline-flex items-center gap-1.5 text-note">
              <NotebookPen size={13} strokeWidth={2.2} aria-hidden="true" />
              {notes} from a team note
            </span>
          )}
          <span>
            {refs.length} source{refs.length === 1 ? "" : "s"}
          </span>
          {answer.as_of && <span>Figures: {answer.as_of.replace("_", " ")} values</span>}
        </p>
      )}
      {runId && <Feedback runId={runId} />}
    </div>
  );
}
