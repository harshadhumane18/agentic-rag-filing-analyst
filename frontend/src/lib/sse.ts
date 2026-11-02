import { toApiError } from "@/lib/api";
import type { AgentEvent } from "@/lib/types";

/**
 * Agent runs stream as Server-Sent Events from POST endpoints (/ask, /runs/{id}/resume), so we
 * read them with fetch rather than EventSource. If the stream drops before `run_finished`
 * (network blip, laptop sleep, a proxy timeout), we backfill from /runs/{id}/events?after=<last
 * seq>, backing off 1, 2, 4, 8 s and then every 15 s: the run keeps going on the server and
 * every event is persisted there. A poll that brings nothing new checks the run itself, so a run
 * that ended without a final event doesn't keep us polling.
 */

export function parseSSE(chunk: string, carry: string): { events: AgentEvent[]; carry: string } {
  const text = (carry + chunk).replace(/\r\n/g, "\n");
  const frames = text.split("\n\n");
  const rest = frames.pop() ?? "";
  const events: AgentEvent[] = [];
  for (const frame of frames) {
    const data = frame
      .split("\n")
      .filter((line) => line.startsWith("data:"))
      .map((line) => line.slice(5).trimStart())
      .join("\n");
    if (data) {
      events.push(JSON.parse(data) as AgentEvent);
    }
  }
  return { events, carry: rest };
}

export type StreamResult = { runId: string | null; conversationId: string | null; finished: boolean };
type Options = { signal?: AbortSignal; sleep?: (ms: number) => Promise<void>; maxPolls?: number };

const wait = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));
const LIVE = new Set(["queued", "running"]);

/** Backfill delay before poll `i`: 1, 2, 4, 8 s, then every 15 s. */
export function backoffMs(i: number): number {
  return i < 4 ? 1000 * 2 ** i : 15_000;
}

export async function streamRun(
  url: string,
  body: unknown,
  onEvent: (e: AgentEvent) => void,
  { signal, sleep = wait, maxPolls = 240 }: Options = {},
): Promise<StreamResult> {
  let lastSeq = 0;
  let runId: string | null = null;
  let finished = false;
  const deliver = (e: AgentEvent) => {
    if (e.seq <= lastSeq) return; // already shown (stream and backfill can overlap)
    lastSeq = e.seq;
    runId = e.run_id;
    if (e.type === "run_finished") finished = true;
    onEvent(e);
  };

  const res = await fetch(url, {
    method: "POST",
    credentials: "include",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body ?? {}),
    signal,
  });
  if (!res.ok || !res.body) {
    throw await toApiError(res);
  }
  const conversationId = res.headers.get("x-conversation-id");
  runId = res.headers.get("x-run-id"); // known even if the stream drops before its first event
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let carry = "";
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      const parsed = parseSSE(decoder.decode(value, { stream: true }), carry);
      carry = parsed.carry;
      parsed.events.forEach(deliver);
    }
  } catch (err) {
    if (signal?.aborted) throw err;
    // dropped mid-stream: fall through to backfill
  }

  let quiet = 0; // polls in a row with nothing new: the backoff restarts when events arrive
  for (let i = 0; runId && !finished && i < maxPolls; i++) {
    const r = await fetch(`/api/v1/runs/${runId}/events?after=${lastSeq}`, { credentials: "include", signal });
    const fresh = r.ok ? ((await r.json()) as AgentEvent[]) : [];
    fresh.forEach(deliver);
    if (finished) break;
    if (r.ok && fresh.length === 0) {
      const s = await fetch(`/api/v1/runs/${runId}`, { credentials: "include", signal });
      if (s.ok && !LIVE.has(((await s.json()) as { status: string }).status)) break; // ended or paused
    }
    quiet = fresh.length > 0 ? 0 : quiet + 1;
    await sleep(backoffMs(Math.max(0, quiet - 1)));
  }
  return { runId, conversationId, finished };
}
