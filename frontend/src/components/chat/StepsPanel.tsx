"use client";

import {
  BookmarkPlus,
  CircleCheck,
  CircleDot,
  CircleX,
  Flag,
  ListOrdered,
  MessageSquareText,
  ScanSearch,
  ShieldAlert,
  ShieldCheck,
  Stamp,
  Wrench,
  type LucideIcon,
} from "lucide-react";
import { useState } from "react";

import type { AgentEvent } from "@/lib/types";

const VISIBLE = 200; // keep the DOM small on long runs

function icon(e: AgentEvent): { Icon: LucideIcon; tone: string } {
  switch (e.type) {
    case "guard":
      return e.passed ? { Icon: ShieldCheck, tone: "text-tick" } : { Icon: ShieldAlert, tone: "text-caution" };
    case "context":
      return { Icon: MessageSquareText, tone: "text-ink-3" };
    case "memory_suggested":
      return { Icon: BookmarkPlus, tone: "text-note" };
    case "plan":
      return { Icon: ListOrdered, tone: "text-ink" };
    case "tool_call":
      return { Icon: Wrench, tone: "text-ink-3" };
    case "tool_result":
      return e.ok ? { Icon: CircleCheck, tone: "text-tick" } : { Icon: CircleX, tone: "text-strike" };
    case "verify":
      return { Icon: Stamp, tone: "text-tick" };
    case "claim":
      return { Icon: CircleCheck, tone: "text-tick" };
    case "approval_required":
      return { Icon: Flag, tone: "text-note" };
    case "answer":
      return { Icon: CircleCheck, tone: "text-tick" };
    case "abstain":
      return { Icon: ScanSearch, tone: "text-caution" };
    case "error":
      return { Icon: CircleX, tone: "text-strike" };
    default:
      return { Icon: CircleDot, tone: "text-ink-3" };
  }
}

function Step({ e }: { e: AgentEvent }) {
  switch (e.type) {
    case "run_started":
      return <span className="text-ink-3">Started</span>;
    case "guard":
      return <span>{e.passed ? "Question accepted by the guards" : `Declined: ${e.reason}`}</span>;
    case "memory_suggested":
      return <span>Suggested a memory to save</span>;
    case "context":
      return (
        <span>
          Understood as <q className="font-serif italic text-ink">{e.standalone}</q>
          {e.memories > 0 && (
            <span className="text-ink-3">
              {" "}
              · {e.memories} saved memor{e.memories === 1 ? "y" : "ies"} used
            </span>
          )}
        </span>
      );
    case "plan":
      return (
        <div>
          <span className="font-semibold">Plan</span>
          <ol className="mt-1 list-decimal space-y-0.5 pl-5 text-ink-2 marker:text-ink-3">
            {e.steps.map((s, i) => (
              <li key={i}>{s}</li>
            ))}
          </ol>
        </div>
      );
    case "tool_call":
      return (
        <span className="block min-w-0">
          <code className="font-mono text-[12px] font-semibold text-ink">{e.name}</code>{" "}
          <span className="break-words font-mono text-[11px] text-ink-3">{JSON.stringify(e.args).slice(0, 120)}</span>
        </span>
      );
    case "tool_result":
      return (
        <span className={e.ok ? "text-ink-2" : "text-strike"}>
          <span>{e.summary}</span>
          {e.evidence_ids.length > 0 && <span className="text-ink-3"> ({e.evidence_ids.join(", ")})</span>}
        </span>
      );
    case "verify":
      return (
        <div>
          <span className="font-semibold text-tick">
            Verified {e.verified} claim{e.verified === 1 ? "" : "s"}
          </span>
          {e.removed.map((r, i) => (
            <p key={i} className="mt-1 text-strike line-through decoration-strike/70" title="Removed: not supported by the evidence">
              {r}
            </p>
          ))}
          {e.unverified_notes.map((r, i) => (
            <p key={i} className="mt-1 text-note">
              Team note, not verified: {r}
            </p>
          ))}
        </div>
      );
    case "claim":
      return <span className="text-ink-2">{e.text}</span>;
    case "approval_required":
      return <span className="font-semibold">Approval needed: {e.tool}</span>;
    case "answer":
      return <span className="font-semibold text-tick">Answer ready</span>;
    case "abstain":
      return <span className="text-caution">Abstained: {e.reason}</span>;
    case "error":
      return <span className="text-strike">Error: {e.message}</span>;
    case "run_finished":
      return (
        <span className="text-ink-3">
          Finished ({e.status}) · {e.steps} tool calls · {e.tokens.toLocaleString()} tokens
        </span>
      );
  }
}

/** The agent's working papers: every step in order, the one in progress under the marker. */
export function StepsPanel({ events, live = false }: { events: AgentEvent[]; live?: boolean }) {
  const [all, setAll] = useState(false);
  const hidden = all ? 0 : Math.max(0, events.length - VISIBLE);
  const shown = events.slice(hidden);
  return (
    <section aria-label="Agent steps" aria-live="polite" className="text-[13px] leading-snug">
      {hidden > 0 && (
        <button type="button" onClick={() => setAll(true)} className="mb-2 text-xs font-semibold text-note underline">
          Show {hidden} earlier steps
        </button>
      )}
      <ol className="relative">
        {shown.map((e, i) => {
          const { Icon, tone } = icon(e);
          const current = live && i === shown.length - 1;
          return (
            <li key={e.seq} className="ink-in relative flex gap-2.5 pb-3 last:pb-0">
              {i < shown.length - 1 && <span aria-hidden="true" className="absolute left-[9px] top-5 bottom-0 w-px bg-rule" />}
              <Icon size={19} strokeWidth={1.9} aria-hidden="true" className={`relative z-10 shrink-0 rounded-full bg-sheet ${tone}`} />
              <div className={`min-w-0 flex-1 rounded px-1.5 py-0.5 ${current ? "marker-sweep bg-[linear-gradient(var(--color-marker-soft),var(--color-marker-soft))]" : ""}`}>
                <Step e={e} />
              </div>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
