import { toApiError } from "@/lib/api";
import type { AgentEvent } from "@/lib/types";

/**
 * Agent runs stream as Server-Sent Events from POST endpoints (/ask, /runs/{id}/resume), so we
 * read them with fetch rather than EventSource. If the stream drops before `run_finished`
 * (network blip, laptop sleep), we backfill from /runs/{id}/events?after=<last seq>: the run
 * keeps going on the server and every event is persisted there.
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
type Options = { signal?: AbortSignal; sleep?: (ms: number) => Promise<void>; pollMs?: number; maxPolls?: number };

const wait = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

export async function streamRun(
  url: string,
  body: unknown,
  onEvent: (e: AgentEvent) => void,
  { signal, sleep = wait, pollMs = 1500, maxPolls = 400 }: Options = {},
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

  for (let i = 0; runId && !finished && i < maxPolls; i++) {
    const r = await fetch(`/api/v1/runs/${runId}/events?after=${lastSeq}`, { credentials: "include", signal });
    if (r.ok) {
      ((await r.json()) as AgentEvent[]).forEach(deliver);
    }
    if (!finished) await sleep(pollMs);
  }
  return { runId, conversationId, finished };
}
