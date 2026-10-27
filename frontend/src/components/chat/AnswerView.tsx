"use client";

import ReactMarkdown from "react-markdown";

import { citationRefs } from "@/lib/citations";
import type { Answer, EvidenceRef } from "@/lib/types";

// [1] and [2 · Team note] markers, as rendered by the backend from verified claims
const MARKER = /\[(\d+)( · Team note)?\]/g;

export function AnswerView({ answer, onCite }: { answer: Answer; onCite: (ref: EvidenceRef) => void }) {
  if (answer.abstained) {
    return (
      <div role="status" className="rounded-lg border border-amber-200 bg-amber-50 p-4 text-amber-900">
        <ReactMarkdown>{answer.answer_markdown}</ReactMarkdown>
        {answer.abstain_reason && <p className="mt-2 text-sm">Reason: {answer.abstain_reason}</p>}
      </div>
    );
  }
  const refs = citationRefs(answer);
  const markdown = answer.answer_markdown.replace(MARKER, (_, n, note) => `[${n}${note ?? ""}](#cite-${n})`);
  return (
    <div className="prose prose-slate max-w-none rounded-lg border border-slate-200 bg-white p-4 text-sm leading-6">
      <ReactMarkdown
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
                className={`mx-0.5 rounded px-1 text-xs font-medium ${
                  isNote ? "bg-purple-100 text-purple-800 hover:bg-purple-200" : "bg-blue-100 text-blue-800 hover:bg-blue-200"
                }`}
              >
                {children}
              </button>
            );
          },
        }}
      >
        {markdown}
      </ReactMarkdown>
      {answer.as_of && <p className="mt-3 text-xs text-slate-500">Figures: {answer.as_of.replace("_", " ")} values.</p>}
    </div>
  );
}
