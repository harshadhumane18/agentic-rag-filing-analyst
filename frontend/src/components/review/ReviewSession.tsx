"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { AnswerView } from "@/components/chat/AnswerView";
import { SourcePanel } from "@/components/chat/SourcePanel";
import { Button, inputClass, labelClass } from "@/components/ui";
import { api } from "@/lib/api";
import type { Answer, EvidenceRef } from "@/lib/types";

type Item = {
  question_id: string;
  type: string;
  question: string;
  expected: Record<string, unknown>;
  answer: Answer | null;
  system_correct: boolean;
  judge_rationale: string | null;
  human_label: "correct" | "wrong" | null;
  note: string | null;
};

function expectedText(e: Record<string, unknown>): string {
  if (e.kind === "numeric") return `${e.value} ${e.unit ?? ""}`.trim();
  if (e.kind === "abstain") return `Should abstain (${e.reason})`;
  if (e.kind === "text" || e.kind === "note") return String(e.reference_answer ?? (e.key_points as string[] | undefined)?.join("; ") ?? "");
  return JSON.stringify(e);
}

type Mode = "spot" | "judge";
const SAMPLES: Record<Mode, { label: string; query: string }> = {
  spot: { label: "Spot check · 20 answers, every type", query: "n=20" },
  judge: { label: "Judge calibration · 40 narrative and team-note answers", query: "n=40&types=narrative,team_note" },
};
type Agreement = {
  n: number;
  agreement: number | null;
  kappa: number | null;
  judge_decided?: { n: number; kappa: number | null; target: number; status: "ok" | "pending" };
};

export function ReviewSession({ runId }: { runId: string }) {
  const [mode, setMode] = useState<Mode>("spot");
  const sample = useQuery({
    queryKey: ["review", runId, mode],
    queryFn: () => api<Item[]>(`/api/v1/evals/runs/${runId}/review-sample?${SAMPLES[mode].query}`),
  });
  const [i, setI] = useState(0);
  const [note, setNote] = useState("");
  const [source, setSource] = useState<EvidenceRef | null>(null);
  const [finished, setFinished] = useState(false);
  const agreement = useQuery({
    queryKey: ["agreement", runId],
    queryFn: () => api<Agreement>(`/api/v1/evals/runs/${runId}/agreement`),
    enabled: finished,
  });
  const items = sample.data ?? [];
  const item = items[i];

  async function label(value: "correct" | "wrong") {
    await api(`/api/v1/evals/runs/${runId}/labels`, {
      method: "POST",
      json: { question_id: item.question_id, label: value, note: note.trim() || null },
    });
    setNote("");
    setSource(null);
    if (i + 1 < items.length) setI(i + 1);
    else setFinished(true);
  }

  if (sample.isLoading) return <p className="text-sm text-ink-3">Loading the sample…</p>;
  if (finished) {
    const a = agreement.data;
    return (
      <div role="status" className="max-w-2xl rounded-lg border border-tick/30 bg-tick-soft p-5 text-sm">
        <p className="font-semibold text-ink">Review complete.</p>
        {a && a.agreement !== null && (
          <p className="mt-1 text-ink-2">
            Automated grading agreement with your labels: {Math.round(a.agreement * 100)}% (n={a.n}, κ={a.kappa?.toFixed(2)})
          </p>
        )}
        {a?.judge_decided && (
          <p className="mt-1 text-ink-2">
            Judge calibration (narrative and team notes):{" "}
            {a.judge_decided.status === "ok"
              ? `κ=${a.judge_decided.kappa?.toFixed(2)} on ${a.judge_decided.n} labels`
              : `${a.judge_decided.n} of ${a.judge_decided.target} labelled`}
          </p>
        )}
      </div>
    );
  }
  const choose = (m: Mode) => {
    setMode(m);
    setI(0);
  };
  const picker = (
    <div role="group" aria-label="Sample" className="flex flex-wrap gap-2 lg:col-span-2">
      {(Object.keys(SAMPLES) as Mode[]).map((m) => (
        <button
          key={m}
          type="button"
          aria-pressed={mode === m}
          onClick={() => choose(m)}
          className={`rounded-md border px-3 py-1.5 text-xs font-semibold ${mode === m ? "border-ink bg-ink text-sheet" : "border-rule bg-sheet text-ink-2 hover:border-ink-3"}`}
        >
          {SAMPLES[m].label}
        </button>
      ))}
    </div>
  );
  if (!item)
    return (
      <div className="space-y-4">
        {picker}
        <p className="text-sm text-ink-3">No answers to review in this sample.</p>
      </div>
    );
  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_22rem]">
      {i === 0 && picker}
      <div className="space-y-4 rounded-lg border border-rule bg-sheet p-5 text-sm shadow-sheet sm:p-7">
        <div className="flex items-center gap-3">
          <p className="text-xs font-semibold text-ink-3">
            {i + 1} of {items.length} · {item.type}
          </p>
          <div aria-hidden="true" className="h-1 flex-1 overflow-hidden rounded-full bg-desk">
            <div className="h-full bg-ink transition-[width] duration-300" style={{ width: `${(i / Math.max(items.length, 1)) * 100}%` }} />
          </div>
        </div>
        <h2 className="text-[1.0625rem] font-bold leading-snug tracking-[-0.01em]">{item.question}</h2>
        <p className="rounded-md border border-rule bg-desk/40 px-3 py-2">
          <span className="font-semibold text-ink-2">Expected:</span> {expectedText(item.expected)}
        </p>
        {item.answer ? <AnswerView answer={item.answer} onCite={setSource} /> : <p className="text-ink-3">No answer recorded.</p>}
        <p className="text-xs text-ink-3">Automated grade: {item.system_correct ? "correct" : "wrong"}. Make your own call before comparing.</p>
        <div>
          <label htmlFor="review-note" className={labelClass}>Note (optional)</label>
          <input id="review-note" value={note} maxLength={1000} onChange={(e) => setNote(e.target.value)} className={`${inputClass} mt-1.5`} />
        </div>
        <div className="flex gap-2">
          <Button variant="approve" onClick={() => label("correct")}>Correct</Button>
          <Button variant="danger" onClick={() => label("wrong")}>Wrong</Button>
        </div>
      </div>
      {source && (
        <div className="rounded-lg border border-rule bg-sheet p-5 shadow-sheet lg:sticky lg:top-8 lg:self-start">
          <SourcePanel source={source} onClose={() => setSource(null)} onOpen={setSource} />
        </div>
      )}
    </div>
  );
}
