"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { ReviewSession } from "@/components/review/ReviewSession";
import { api } from "@/lib/api";
import type { Me } from "@/lib/types";

type Run = { id: string; pipeline: string; started_at: string; correct: number | null };

export default function ReviewPage() {
  const me = useQuery({ queryKey: ["me"], queryFn: () => api<Me>("/api/v1/auth/me") });
  const runs = useQuery({
    queryKey: ["eval-runs"],
    queryFn: () => api<Run[]>("/api/v1/evals/runs"),
    enabled: me.data?.role === "admin",
  });
  const [runId, setRunId] = useState<string | null>(null);
  if (me.data && me.data.role !== "admin") {
    return <p className="text-sm text-slate-600">The human review is for team admins.</p>;
  }
  return (
    <div className="space-y-4">
      <h1 className="text-lg font-semibold">Human spot check</h1>
      <p className="max-w-3xl text-sm text-slate-600">
        Label 20 answers from an evaluation run as correct or wrong, judging by the expected answer and the cited
        sources. Your labels measure how well the automated grading agrees with a person.
      </p>
      {!runId ? (
        <ul className="divide-y divide-slate-100 rounded-lg border border-slate-200 bg-white text-sm">
          {runs.data?.length === 0 && <li className="p-3 text-slate-500">No finished evaluation runs yet.</li>}
          {runs.data?.map((r) => (
            <li key={r.id} className="flex items-center gap-3 p-3">
              <span className="font-medium">{r.pipeline}</span>
              <span className="text-slate-500">{new Date(r.started_at).toLocaleString()}</span>
              {r.correct !== null && <span>{Math.round(r.correct * 100)}% correct (automated)</span>}
              <button type="button" onClick={() => setRunId(r.id)} className="ml-auto rounded bg-slate-900 px-3 py-1 text-white">
                Review
              </button>
            </li>
          ))}
        </ul>
      ) : (
        <ReviewSession runId={runId} />
      )}
    </div>
  );
}
