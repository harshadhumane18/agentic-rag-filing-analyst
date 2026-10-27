"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useParams } from "next/navigation";
import { useRef, useState } from "react";
import ReactMarkdown from "react-markdown";

import { AnswerView } from "@/components/chat/AnswerView";
import { ApprovalCard } from "@/components/chat/ApprovalCard";
import { MemoryCard } from "@/components/memory/MemoryCard";
import { AskBox } from "@/components/chat/AskBox";
import { ConversationList } from "@/components/chat/ConversationList";
import { SourcePanel } from "@/components/chat/SourcePanel";
import { StepsPanel } from "@/components/chat/StepsPanel";
import { ApiError, api } from "@/lib/api";
import { streamRun } from "@/lib/sse";
import type { AgentEvent, Answer, EvidenceRef, Me, Message } from "@/lib/types";

type Turn = { question: string; events: AgentEvent[] };

function PastAnswer({ runId, fallback, onCite }: { runId: string | null; fallback: string; onCite: (r: EvidenceRef) => void }) {
  const run = useQuery({
    queryKey: ["run", runId],
    queryFn: () => api<{ answer: Answer | null }>(`/api/v1/runs/${runId}`),
    enabled: !!runId,
  });
  if (run.data?.answer) return <AnswerView answer={run.data.answer} onCite={onCite} />;
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-4 text-sm">
      <ReactMarkdown>{fallback}</ReactMarkdown>
    </div>
  );
}

export default function ChatPage() {
  const params = useParams<{ id?: string[] }>();
  const [conversationId, setConversationId] = useState<string | null>(params.id?.[0] ?? null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [source, setSource] = useState<EvidenceRef | null>(null);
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
  const current = turns.at(-1);

  return (
    <div className="grid gap-6 lg:grid-cols-[16rem_1fr_22rem]">
      <aside className="lg:sticky lg:top-6 lg:self-start">
        <ConversationList activeId={conversationId} />
      </aside>

      <section aria-label="Conversation" className="flex min-w-0 flex-col gap-4">
        {history.data?.map((m) =>
          m.role === "user" ? (
            <p key={m.id} className="self-end rounded-lg bg-slate-900 px-4 py-2 text-white">
              {m.content}
            </p>
          ) : (
            <PastAnswer key={m.id} runId={m.run_id} fallback={m.content} onCite={setSource} />
          ),
        )}
        {turns.map((t, i) => {
          const answer = t.events.find((e) => e.type === "answer");
          const abstain = t.events.find((e) => e.type === "abstain");
          const approval = t.events.find((e) => e.type === "approval_required");
          const suggestion = t.events.find((e) => e.type === "memory_suggested");
          const runId = t.events[0]?.run_id;
          return (
            <div key={i} className="flex flex-col gap-3">
              {t.question && <p className="self-end rounded-lg bg-slate-900 px-4 py-2 text-white">{t.question}</p>}
              {approval && approval.type === "approval_required" && runId && (
                <ApprovalCard
                  event={approval}
                  onDecided={(approved, jobId) =>
                    run(`/api/v1/runs/${runId}/resume`, { approved, job_id: jobId }, true)
                  }
                />
              )}
              {suggestion && suggestion.type === "memory_suggested" && <MemoryCard content={suggestion.content} />}
              {answer && answer.type === "answer" && <AnswerView answer={answer.answer} onCite={setSource} />}
              {abstain && abstain.type === "abstain" && !answer && !suggestion && (
                <AnswerView
                  answer={{ answer_markdown: "I couldn't answer that from verified evidence.", claims: [], confidence: 0, abstained: true, abstain_reason: abstain.reason, as_of: null }}
                  onCite={setSource}
                />
              )}
              {busy && i === turns.length - 1 && !answer && !abstain && (
                <p className="text-sm text-slate-500" aria-live="polite">
                  Researching… follow the steps on the right.
                </p>
              )}
            </div>
          );
        })}
        {error && (
          <p role="alert" className="text-sm text-red-700">
            {error}
          </p>
        )}
        {turns.length === 0 && !history.data?.length && (
          <div className="rounded-lg border border-dashed border-slate-300 p-6 text-sm text-slate-600">
            Ask about any covered company&apos;s 10-K or 10-Q, or your team&apos;s notes. Every number is checked against
            the filings and every claim is cited{me.data ? ` · team ${me.data.team.slug}` : ""}.
          </div>
        )}
        <div className="sticky bottom-0 bg-slate-50 pb-2 pt-2">
          <AskBox busy={busy} onAsk={ask} />
        </div>
      </section>

      <aside aria-label={source ? "Source" : "Agent steps"} className="lg:sticky lg:top-6 lg:max-h-[85vh] lg:self-start lg:overflow-auto">
        {source ? (
          <SourcePanel source={source} onClose={() => setSource(null)} onOpen={setSource} />
        ) : (
          <div className="rounded-lg border border-slate-200 bg-white p-4">
            <h2 className="mb-3 text-sm font-semibold">Agent steps</h2>
            {current ? <StepsPanel events={current.events} /> : <p className="text-sm text-slate-500">Steps appear here live.</p>}
          </div>
        )}
      </aside>
    </div>
  );
}
