"use client";

import { useQuery } from "@tanstack/react-query";
import { ClipboardCheck } from "lucide-react";
import { useState } from "react";

import { ReviewSession } from "@/components/review/ReviewSession";
import { Button, PageHead } from "@/components/ui";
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
    return <p className="text-sm text-ink-2">The human review is for team admins.</p>;
  }
  return (
    <div>
      <PageHead title="Human spot check">
        Label 20 answers from an evaluation run as correct or wrong, judging by the expected answer and the cited sources. Your labels measure how
        well the automated grading agrees with a person.
      </PageHead>
      {!runId ? (
        <ul className="max-w-4xl divide-y divide-rule rounded-lg border border-rule bg-sheet text-sm shadow-sheet">
          {runs.data?.length === 0 && <li className="px-5 py-6 text-ink-3">No finished evaluation runs yet.</li>}
          {runs.data?.map((r) => (
            <li key={r.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 px-5 py-3.5">
              <ClipboardCheck size={18} strokeWidth={1.8} aria-hidden="true" className="text-ink-3" />
              <span className="w-20 font-semibold capitalize text-ink">{r.pipeline}</span>
              <span className="text-ink-3">{new Date(r.started_at).toLocaleString()}</span>
              {r.correct !== null && (
                <span className="text-ink-2">
                  <span className="font-semibold text-ink">{Math.round(r.correct * 100)}%</span> correct (automated)
                </span>
              )}
              <Button size="sm" variant="secondary" onClick={() => setRunId(r.id)} className="ml-auto">
                Review
              </Button>
            </li>
          ))}
        </ul>
      ) : (
        <ReviewSession runId={runId} />
      )}
    </div>
  );
}
