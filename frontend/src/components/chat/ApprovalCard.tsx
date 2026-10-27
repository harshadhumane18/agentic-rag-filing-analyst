"use client";

import { useState } from "react";

import { ApiError, api } from "@/lib/api";
import type { AgentEvent } from "@/lib/types";

type ApprovalEvent = AgentEvent & { type: "approval_required" };

export function ApprovalCard({
  event,
  onDecided,
}: {
  event: ApprovalEvent;
  onDecided: (approved: boolean, jobId: string | null) => void;
}) {
  const [state, setState] = useState<"open" | "busy" | "done">("open");
  const [error, setError] = useState<string | null>(null);
  const what = `${event.tool.replace("_", " ")} ${String(event.args.ticker ?? "")}`.trim();

  async function decide(approve: boolean) {
    setState("busy");
    setError(null);
    try {
      const d = await api<{ status: string; job_id: string | null }>(
        `/api/v1/approvals/${event.approval_id}/${approve ? "approve" : "reject"}`,
        { method: "POST" },
      );
      setState("done");
      onDecided(approve, d.job_id);
    } catch (err) {
      setState("open");
      setError(err instanceof ApiError ? err.message : "Couldn't record the decision.");
    }
  }

  return (
    <div role="group" aria-label="Approval request" className="rounded-lg border border-blue-200 bg-blue-50 p-4 text-sm">
      <p className="font-medium">This company isn&apos;t covered yet. The agent proposes: {what}.</p>
      {event.inline ? (
        state === "done" ? (
          <p className="mt-2 text-slate-700">Decision recorded.</p>
        ) : (
          <div className="mt-3 flex gap-2">
            <button type="button" disabled={state === "busy"} onClick={() => decide(true)} className="rounded-md bg-slate-900 px-3 py-1.5 text-white disabled:opacity-50">
              Approve ingestion
            </button>
            <button type="button" disabled={state === "busy"} onClick={() => decide(false)} className="rounded-md border border-slate-300 bg-white px-3 py-1.5 disabled:opacity-50">
              Reject
            </button>
          </div>
        )
      ) : (
        <p className="mt-2 text-slate-700">Sent to your team admin for approval. You&apos;ll get a notification when it&apos;s decided.</p>
      )}
      {error && <p role="alert" className="mt-2 text-red-700">{error}</p>}
    </div>
  );
}
