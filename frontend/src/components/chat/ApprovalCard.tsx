"use client";

import { Building2 } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui";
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
  const ticker = String(event.args.ticker ?? "");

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
    <div role="group" aria-label="Approval request" className="flex gap-3 rounded-md border border-note/30 bg-note-soft p-4 text-sm">
      <Building2 size={20} strokeWidth={1.8} aria-hidden="true" className="mt-0.5 shrink-0 text-note" />
      <div className="min-w-0 flex-1">
        <p className="font-semibold text-ink">
          {ticker || "This company"} isn&apos;t covered yet. The agent proposes adding its filings ({event.tool.replace("_", " ")}).
        </p>
        <p className="mt-0.5 text-ink-2">Ingestion fetches its 10-K/10-Q filings and XBRL facts from EDGAR, for every team to use.</p>
        {event.inline ? (
          state === "done" ? (
            <p className="mt-3 font-semibold text-ink-2">Decision recorded.</p>
          ) : (
            <div className="mt-3 flex flex-wrap gap-2">
              <Button disabled={state === "busy"} onClick={() => decide(true)} size="sm">
                Approve ingestion
              </Button>
              <Button variant="secondary" disabled={state === "busy"} onClick={() => decide(false)} size="sm">
                Reject
              </Button>
            </div>
          )
        ) : (
          <p className="mt-3 text-ink-2">Sent to your team admin for approval. You&apos;ll get a notification when it&apos;s decided.</p>
        )}
        {error && (
          <p role="alert" className="mt-2 text-strike">
            {error}
          </p>
        )}
      </div>
    </div>
  );
}
