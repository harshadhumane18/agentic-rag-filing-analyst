"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { AnswerView } from "@/components/chat/AnswerView";
import { SourcePanel } from "@/components/chat/SourcePanel";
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

export function ReviewSession({ runId }: { runId: string }) {
  const sample = useQuery({ queryKey: ["review", runId], queryFn: () => api<Item[]>(`/api/v1/evals/runs/${runId}/review-sample?n=20`) });
  const [i, setI] = useState(0);
  const [note, setNote] = useState("");
  const [source, setSource] = useState<EvidenceRef | null>(null);
  const [finished, setFinished] = useState(false);
  const agreement = useQuery({
    queryKey: ["agreement", runId],
    queryFn: () => api<{ n: number; agreement: number | null; kappa: number | null }>(`/api/v1/evals/runs/${runId}/agreement`),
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

  if (sample.isLoading) return <p className="text-sm text-slate-500">Loading the sample…</p>;
  if (finished) {
    const a = agreement.data;
    return (
      <div role="status" className="rounded-lg border border-green-200 bg-green-50 p-4 text-sm">
        <p className="font-medium">Review complete.</p>
        {a && a.agreement !== null && (
          <p className="mt-1">
            Automated grading agreement with your labels: {Math.round(a.agreement * 100)}% (n={a.n}, κ={a.kappa?.toFixed(2)})
          </p>
        )}
      </div>
    );
  }
  if (!item) return <p className="text-sm text-slate-500">No answers to review in this run.</p>;
  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_22rem]">
      <div className="space-y-3 text-sm">
        <p className="text-slate-500">
          {i + 1} of {items.length} · {item.type}
        </p>
        <h2 className="text-base font-semibold">{item.question}</h2>
        <p>
          <span className="font-medium">Expected:</span> {expectedText(item.expected)}
        </p>
        {item.answer ? <AnswerView answer={item.answer} onCite={setSource} /> : <p className="text-slate-500">No answer recorded.</p>}
        <p className="text-xs text-slate-500">Automated grade: {item.system_correct ? "correct" : "wrong"}. Make your own call before comparing.</p>
        <div>
          <label htmlFor="review-note" className="block font-medium">Note (optional)</label>
          <input id="review-note" value={note} maxLength={1000} onChange={(e) => setNote(e.target.value)} className="mt-1 w-full rounded border border-slate-300 px-2 py-1" />
        </div>
        <div className="flex gap-2">
          <button type="button" onClick={() => label("correct")} className="rounded-md bg-green-700 px-4 py-2 text-white">Correct</button>
          <button type="button" onClick={() => label("wrong")} className="rounded-md bg-red-700 px-4 py-2 text-white">Wrong</button>
        </div>
      </div>
      {source && <SourcePanel source={source} onClose={() => setSource(null)} onOpen={setSource} />}
    </div>
  );
}
