"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { History, PanelLeft, RotateCw, ShieldCheck } from "lucide-react";
import { useParams } from "next/navigation";
import { useRef, useState, type ReactNode } from "react";
import { SafeMarkdown } from "@/components/SafeMarkdown";

import { AnswerView } from "@/components/chat/AnswerView";
import { ApprovalCard } from "@/components/chat/ApprovalCard";
import { AskBox } from "@/components/chat/AskBox";
import { ConversationList } from "@/components/chat/ConversationList";
import { SourcePanel } from "@/components/chat/SourcePanel";
import { StepsPanel } from "@/components/chat/StepsPanel";
import { MemoryCard } from "@/components/memory/MemoryCard";
import { Button } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { outcome } from "@/lib/outcomes";
import { streamRun } from "@/lib/sse";
import type { AgentEvent, Answer, EvidenceRef, Me, Message } from "@/lib/types";

type Turn = { question: string; events: AgentEvent[] };
type Entry = { key: string; question: string; runId: string | null; reply: Message | null };
type Run = { status: string; answer: Answer | null };

const EXAMPLES = [
  "What was Apple's total revenue in fiscal 2024?",
  "What was Walmart's operating margin in fiscal 2024?",
  "Which had higher net income in 2023, JPMorgan Chase or Bank of America?",
  "What does our JPMorgan note expect for net interest income?",
];
const RESUMABLE = new Set(["running", "interrupted"]);

/** One question and its answer, on one sheet: the question is the heading. */
function Sheet({ question, children }: { question: string; children: ReactNode }) {
  return (
    <article className="ink-in rounded-lg border border-rule bg-sheet shadow-sheet">
      {question && (
        <h2 className="border-b border-rule px-5 py-4 text-[1.0625rem] font-bold leading-snug tracking-[-0.01em] text-ink sm:px-7">
          {question}
        </h2>
      )}
      <div className="space-y-4 px-5 py-5 sm:px-7 sm:py-6">{children}</div>
    </article>
  );
}

function Pending({ events }: { events: AgentEvent[] }) {
  const last = events.at(-1);
  const doing =
    !last || last.type === "run_started" || last.type === "guard"
      ? "Reading the question"
      : last.type === "context"
        ? "Planning the research"
        : last.type === "plan"
          ? "Gathering evidence"
          : last.type === "tool_call"
            ? `Running ${last.name}`
            : last.type === "tool_result"
              ? "Weighing the evidence"
              : last.type === "verify"
                ? "Checking every claim"
                : last.type === "claim"
                  ? "Writing the answer"
                  : "Working";
  const verified = events.filter((e) => e.type === "claim");
  return (
    <div>
      <p aria-live="polite" className="text-sm font-semibold text-ink-2">
        Researching · {doing}…
      </p>
      {verified.length > 0 && (
        <ul aria-label="Verified so far" className="mt-3 space-y-1 text-sm text-ink-2">
          {verified.map((e) => (
            <li key={e.seq} className="flex gap-2">
              <span aria-hidden="true" className="text-tick">
                ✓
              </span>
              <span>{e.type === "claim" ? e.text : null}</span>
            </li>
          ))}
        </ul>
      )}
      <div aria-hidden="true" className="mt-4 space-y-2.5">
        <div className="skeleton-line h-3.5 w-11/12 rounded" />
        <div className="skeleton-line h-3.5 w-full rounded" />
        <div className="skeleton-line h-3.5 w-3/4 rounded" />
      </div>
    </div>
  );
}

function PastReply({ entry, onCite, onResume }: { entry: Entry; onCite: (r: EvidenceRef) => void; onResume: (runId: string) => void }) {
  const run = useQuery({
    queryKey: ["run", entry.runId],
    queryFn: () => api<Run>(`/api/v1/runs/${entry.runId}`),
    enabled: !!entry.runId,
  });
  if (run.data?.answer) return <AnswerView answer={run.data.answer} onCite={onCite} runId={entry.runId} />;
  if (entry.reply) {
    return (
      <div className="filing-prose">
        <SafeMarkdown>{entry.reply.content}</SafeMarkdown>
      </div>
    );
  }
  if (run.data && RESUMABLE.has(run.data.status) && entry.runId) {
    const runId = entry.runId;
    return (
      <div className="flex flex-wrap items-center gap-3">
        <History size={20} strokeWidth={1.8} aria-hidden="true" className="text-caution" />
        <p className="text-[15px] text-ink-2">This run stopped before it finished. Its progress is checkpointed, so it can pick up where it left off.</p>
        <Button size="sm" onClick={() => onResume(runId)}>
          <RotateCw size={14} strokeWidth={2.2} aria-hidden="true" />
          Resume
        </Button>
      </div>
    );
  }
  return <p className="text-sm text-ink-3">{run.isLoading ? "Loading…" : "No answer was recorded."}</p>;
}

function entriesOf(messages: Message[]): Entry[] {
  const out: Entry[] = [];
  for (const m of messages) {
    if (m.role === "user") out.push({ key: m.id, question: m.content, runId: m.run_id, reply: null });
    else if (out.length && !out[out.length - 1].reply) out[out.length - 1].reply = m;
    else out.push({ key: m.id, question: "", runId: m.run_id, reply: m });
  }
  return out;
}

export default function ChatPage() {
  const params = useParams<{ id?: string[] }>();
  const [conversationId, setConversationId] = useState<string | null>(params.id?.[0] ?? null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [source, setSource] = useState<EvidenceRef | null>(null);
  const [showList, setShowList] = useState(false);
  const [resumed, setResumed] = useState<Set<string>>(new Set());
  const abort = useRef<AbortController | null>(null);
  const qc = useQueryClient();
  const me = useQuery({ queryKey: ["me"], queryFn: () => api<Me>("/api/v1/auth/me") });
  const history = useQuery({
    queryKey: ["messages", conversationId],
    queryFn: () => api<Message[]>(`/api/v1/conversations/${conversationId}/messages`),
    enabled: !!conversationId && turns.length === 0,
  });

  async function run(url: string, body: unknown, append: boolean, question = "") {
    setBusy(true);
    setError(null);
    setSource(null);
    abort.current = new AbortController();
    if (!append) setTurns((t) => [...t, { question, events: [] }]);
    const push = (e: AgentEvent) =>
      setTurns((t) => t.map((turn, i) => (i === t.length - 1 ? { ...turn, events: [...turn.events, e] } : turn)));
    try {
      const res = await streamRun(url, body, push, { signal: abort.current.signal });
      if (res.conversationId && !conversationId) {
        setConversationId(res.conversationId);
        window.history.replaceState(null, "", `/chat/${res.conversationId}`);
      }
      await qc.invalidateQueries({ queryKey: ["conversations"] });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "The connection failed. Your run continues on the server; refresh to see it.");
    } finally {
      setBusy(false);
    }
  }

  const ask = (question: string) => run("/api/v1/ask", { question, conversation_id: conversationId }, false, question);
  const resume = (entry: Entry) => (runId: string) => {
    setResumed((s) => new Set(s).add(runId));
    void run(`/api/v1/runs/${runId}/resume`, {}, false, entry.question);
  };
  const current = turns.at(-1);
  const entries = entriesOf(history.data ?? []).filter((e) => !e.runId || !resumed.has(e.runId) || e.reply);
  const empty = turns.length === 0 && !history.data?.length && !history.isLoading;

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_20rem] xl:grid-cols-[minmax(0,1fr)_24rem]">
      <aside className={showList ? "block lg:hidden" : "hidden"}>
        <ConversationList activeId={conversationId} />
      </aside>

      <section aria-label="Conversation" className="flex min-w-0 flex-col gap-5">
        <div className="flex items-center gap-3 lg:hidden">
          <Button variant="ghost" size="sm" onClick={() => setShowList((s) => !s)} aria-expanded={showList}>
            <PanelLeft size={15} strokeWidth={2} aria-hidden="true" />
            Conversations
          </Button>
        </div>

        {entries.map((e) => (
          <Sheet key={e.key} question={e.question}>
            <PastReply entry={e} onCite={setSource} onResume={resume(e)} />
          </Sheet>
        ))}

        {turns.map((t, i) => {
          const answer = t.events.find((e) => e.type === "answer");
          const abstain = t.events.find((e) => e.type === "abstain");
          const approval = t.events.find((e) => e.type === "approval_required");
          const suggestion = t.events.find((e) => e.type === "memory_suggested");
          const runId = t.events[0]?.run_id;
          const pending = busy && i === turns.length - 1 && !answer && !abstain;
          return (
            <Sheet key={i} question={t.question}>
              {approval && approval.type === "approval_required" && runId && (
                <ApprovalCard event={approval} onDecided={(approved, jobId) => run(`/api/v1/runs/${runId}/resume`, { approved, job_id: jobId }, true)} />
              )}
              {suggestion && suggestion.type === "memory_suggested" && <MemoryCard content={suggestion.content} />}
              {answer && answer.type === "answer" && <AnswerView answer={answer.answer} onCite={setSource} runId={answer.run_id} />}
              {abstain && abstain.type === "abstain" && !answer && !suggestion && (
                <AnswerView
                  answer={{ answer_markdown: outcome(abstain.reason).text, claims: [], confidence: 0, abstained: true, abstain_reason: abstain.reason, as_of: null }}
                  onCite={setSource}
                />
              )}
              {pending && <Pending events={t.events} />}
            </Sheet>
          );
        })}

        {error && (
          <p role="alert" className="rounded-md border border-strike/30 bg-strike-soft px-4 py-3 text-sm text-strike">
            {error}
          </p>
        )}

        {empty && (
          <div className="ink-in rounded-lg border border-rule bg-sheet px-6 py-8 shadow-sheet sm:px-9 sm:py-10">
            <h1 className="max-w-[24ch] text-[1.9rem] font-bold leading-[1.15] tracking-[-0.025em] text-ink">
              Ask the filings. Every figure comes back <span className="marker">with its source</span>.
            </h1>
            <p className="mt-3 max-w-[60ch] text-[15px] leading-relaxed text-ink-2">
              Answers are built from 10-K and 10-Q text, exact XBRL facts and your team&apos;s private notes. Each claim is checked
              against the evidence before you see it; when nothing checks out, the analyst says so instead of guessing.
            </p>
            <h2 className="mt-7 text-xs font-semibold text-ink-3">Try one</h2>
            <ul className="mt-2 divide-y divide-rule border-y border-rule">
              {EXAMPLES.map((q) => (
                <li key={q}>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => ask(q)}
                    className="group flex w-full items-center justify-between gap-4 py-3 text-left font-serif text-[16px] text-ink transition-colors duration-150 hover:bg-marker-soft/60 disabled:opacity-50"
                  >
                    {q}
                    <span aria-hidden="true" className="font-sans text-xs font-semibold text-ink-3 group-hover:text-ink">
                      Ask
                    </span>
                  </button>
                </li>
              ))}
            </ul>
            {me.data && (
              <p className="mt-5 inline-flex items-center gap-1.5 text-xs text-ink-3">
                <ShieldCheck size={14} strokeWidth={2} aria-hidden="true" className="text-tick" />
                Notes and memories you see here belong to team {me.data.team.slug} only.
              </p>
            )}
          </div>
        )}

        <div className="sticky bottom-0 z-10 -mx-1 bg-gradient-to-t from-desk from-70% to-transparent px-1 pb-3 pt-6">
          <AskBox busy={busy} onAsk={ask} />
        </div>
      </section>

      <aside
        aria-label={source ? "Source" : "Working papers"}
        className={`${!source && !current ? "hidden lg:block" : ""} lg:sticky lg:top-8 lg:max-h-[calc(100vh-4rem)] lg:self-start lg:overflow-auto`}
      >
        <div className="rounded-lg border border-rule bg-sheet p-5 shadow-sheet">
          {source ? (
            <SourcePanel source={source} onClose={() => setSource(null)} onOpen={setSource} />
          ) : (
            <>
              <h2 className="text-[15px] font-bold">Agent steps</h2>
              <p className="mb-4 mt-0.5 text-xs text-ink-3">The working papers for the latest question, as they happen.</p>
              {current ? (
                <StepsPanel events={current.events} live={busy} />
              ) : (
                <ol className="space-y-2 text-[13px] text-ink-2">
                  {[
                    ["Guard", "refuses advice, injections and off-topic questions before any model sees them"],
                    ["Plan", "breaks the question into lookups"],
                    ["Tools", "exact XBRL facts, filing search, sandboxed calculations"],
                    ["Verify", "every number must match its evidence; unsupported claims are struck"],
                  ].map(([k, v]) => (
                    <li key={k} className="flex gap-2">
                      <span className="w-14 shrink-0 font-semibold text-ink">{k}</span>
                      <span>{v}</span>
                    </li>
                  ))}
                </ol>
              )}
            </>
          )}
        </div>
      </aside>
    </div>
  );
}
