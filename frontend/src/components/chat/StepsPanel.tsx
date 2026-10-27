"use client";

import { useState } from "react";

import type { AgentEvent } from "@/lib/types";

const VISIBLE = 200; // keep the DOM small on long runs

function Step({ e }: { e: AgentEvent }) {
  switch (e.type) {
    case "run_started":
      return <span className="text-slate-500">Started</span>;
    case "guard":
      return <span>{e.passed ? "Question accepted" : `Declined: ${e.reason}`}</span>;
    case "memory_suggested":
      return <span>Suggested a memory to save</span>;
    case "context":
      return (
        <span>
          Understood as <q className="italic">{e.standalone}</q>
          {e.memories > 0 && <span className="text-slate-500"> · {e.memories} saved memor{e.memories === 1 ? "y" : "ies"} used</span>}
        </span>
      );
    case "plan":
      return (
        <div>
          <span className="font-medium">Plan</span>
          <ol className="ml-5 list-decimal">
            {e.steps.map((s, i) => (
              <li key={i}>{s}</li>
            ))}
          </ol>
        </div>
      );
    case "tool_call":
      return (
        <span>
          → <code className="rounded bg-slate-100 px-1">{e.name}</code>{" "}
          <span className="text-slate-500">{JSON.stringify(e.args).slice(0, 120)}</span>
        </span>
      );
    case "tool_result":
      return (
        <span className={e.ok ? "text-slate-700" : "text-red-700"}>
          {e.ok ? "✓" : "✗"} {e.summary}
          {e.evidence_ids.length > 0 && <span className="text-slate-500"> ({e.evidence_ids.join(", ")})</span>}
        </span>
      );
    case "verify":
      return (
        <div>
          <span className="font-medium">Verified {e.verified} claim{e.verified === 1 ? "" : "s"}</span>
          {e.removed.map((r, i) => (
            <p key={i} className="text-red-700 line-through" title="Removed: not supported by the evidence">
              {r}
            </p>
          ))}
          {e.unverified_notes.map((r, i) => (
            <p key={i} className="text-purple-800">
              Team note, not verified: {r}
            </p>
          ))}
        </div>
      );
    case "approval_required":
      return <span className="font-medium">Approval needed: {e.tool}</span>;
    case "answer":
      return <span className="font-medium text-green-800">Answer ready</span>;
    case "abstain":
      return <span className="text-amber-800">Abstained: {e.reason}</span>;
    case "error":
      return <span className="text-red-700">Error: {e.message}</span>;
    case "run_finished":
      return (
        <span className="text-slate-500">
          Finished ({e.status}) · {e.steps} tool calls · {e.tokens.toLocaleString()} tokens
        </span>
      );
  }
}

export function StepsPanel({ events }: { events: AgentEvent[] }) {
  const [all, setAll] = useState(false);
  const hidden = all ? 0 : Math.max(0, events.length - VISIBLE);
  return (
    <section aria-label="Agent steps" aria-live="polite" className="space-y-2 text-sm">
      {hidden > 0 && (
        <button type="button" onClick={() => setAll(true)} className="text-xs text-blue-700 underline">
          Show {hidden} earlier steps
        </button>
      )}
      <ol className="space-y-2">
        {events.slice(hidden).map((e) => (
          <li key={e.seq} className="border-l-2 border-slate-200 pl-3">
            <Step e={e} />
          </li>
        ))}
      </ol>
    </section>
  );
}
