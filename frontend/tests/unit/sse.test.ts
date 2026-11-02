import { describe, expect, it, vi } from "vitest";

import { citationRefs } from "@/lib/citations";
import { parseSSE, streamRun } from "@/lib/sse";
import type { AgentEvent, Answer } from "@/lib/types";

const ev = (seq: number, type: string, extra: object = {}) => ({ run_id: "r1", seq, ts: "t", type, ...extra });
const frame = (e: object) => `event: ${(e as { type: string }).type}\nid: ${(e as { seq: number }).seq}\ndata: ${JSON.stringify(e)}\n\n`;

function streamOf(chunks: string[]): Response {
  const body = new ReadableStream<Uint8Array>({
    start(c) {
      for (const ch of chunks) c.enqueue(new TextEncoder().encode(ch));
      c.close();
    },
  });
  return new Response(body, { status: 200, headers: { "x-conversation-id": "c1" } });
}

describe("parseSSE", () => {
  it("parses frames split across network chunks", () => {
    const text = frame(ev(1, "run_started", { question: "q" })) + frame(ev(2, "plan", { steps: ["a"] }));
    const cut = 37;
    const first = parseSSE(text.slice(0, cut), "");
    const second = parseSSE(text.slice(cut), first.carry);
    expect([...first.events, ...second.events].map((e) => e.seq)).toEqual([1, 2]);
    expect(second.carry).toBe("");
  });
});

describe("streamRun", () => {
  it("parser resumes from last seq after a dropped stream", async () => {
    const dropped = streamOf([frame(ev(1, "run_started", { question: "q" })), frame(ev(2, "plan", { steps: [] }))]);
    const backfill = [[ev(3, "tool_call", { name: "x", args: {} })], [ev(4, "run_finished", { status: "done", steps: 1, tokens: 5 })]];
    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(dropped)
      .mockResolvedValueOnce(new Response(JSON.stringify(backfill[0]), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify(backfill[1]), { status: 200 }));
    const seen: AgentEvent[] = [];
    const result = await streamRun("/api/v1/ask", { question: "q" }, (e) => seen.push(e), { sleep: async () => {} });
    expect(seen.map((e) => e.seq)).toEqual([1, 2, 3, 4]);
    expect(String(fetchSpy.mock.calls[1][0])).toBe("/api/v1/runs/r1/events?after=2");
    expect(String(fetchSpy.mock.calls[2][0])).toBe("/api/v1/runs/r1/events?after=3");
    expect(result).toEqual({ runId: "r1", conversationId: "c1", finished: true });
  });

  it("ignores duplicate events delivered by both the stream and the backfill", async () => {
    vi.spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(streamOf([frame(ev(1, "run_started", { question: "q" }))]))
      .mockResolvedValueOnce(new Response(JSON.stringify([ev(1, "run_started", { question: "q" }), ev(2, "run_finished", { status: "done", steps: 0, tokens: 0 })])));
    const seen: AgentEvent[] = [];
    await streamRun("/api/v1/ask", {}, (e) => seen.push(e), { sleep: async () => {} });
    expect(seen.map((e) => e.seq)).toEqual([1, 2]);
  });
});

describe("citationRefs", () => {
  it("numbers sources in order of first citation, like the backend renderer", () => {
    const fact = { kind: "fact", fact_id: "f1", concept: "Revenues", company_cik: "1", period_end: "2024-09-28", value: "1", unit: "USD", filing_accession: "a" } as const;
    const note = { kind: "chunk", chunk_id: "n1", document_id: "d", char_start: 0, char_end: 5, source_kind: "team_note" } as const;
    const answer = {
      answer_markdown: "", confidence: 1, abstained: false, abstain_reason: null, as_of: null,
      claims: [
        { text: "a", kind: "numeric", citations: [fact], verified: true, unverified_note: null },
        { text: "b", kind: "textual", citations: [note, fact], verified: true, unverified_note: null },
      ],
    } satisfies Answer;
    expect(citationRefs(answer)).toEqual([fact, note]);
  });
});

describe("reconnecting", () => {
  it("backs off 1, 2, 4, 8 s and then polls every 15 s", async () => {
    const { backoffMs } = await import("@/lib/sse");
    expect([0, 1, 2, 3, 4, 9].map(backoffMs)).toEqual([1000, 2000, 4000, 8000, 15000, 15000]);
  });

  it("uses the X-Run-Id header when the stream drops before any event, then shows the answer", async () => {
    const empty = new Response(new ReadableStream({ start: (c) => c.close() }), {
      status: 200,
      headers: { "x-conversation-id": "c1", "x-run-id": "r9" },
    });
    const answer = { answer_markdown: "Revenue was $391B.", claims: [], confidence: 1, abstained: false, abstain_reason: null, as_of: null };
    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(empty)
      .mockResolvedValueOnce(new Response("[]", { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ status: "running" }), { status: 200 }))
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify([
            { ...ev(5, "answer", { answer }), run_id: "r9" },
            { ...ev(6, "run_finished", { status: "done", steps: 2, tokens: 9 }), run_id: "r9" },
          ]),
          { status: 200 },
        ),
      );
    const sleeps: number[] = [];
    const seen: AgentEvent[] = [];
    const result = await streamRun("/api/v1/ask", {}, (e) => seen.push(e), { sleep: async (ms) => void sleeps.push(ms) });
    expect(String(fetchSpy.mock.calls[1][0])).toBe("/api/v1/runs/r9/events?after=0");
    expect(String(fetchSpy.mock.calls[2][0])).toBe("/api/v1/runs/r9");
    expect(sleeps).toEqual([1000]);
    expect(seen.map((e) => e.type)).toEqual(["answer", "run_finished"]);
    expect(result).toEqual({ runId: "r9", conversationId: "c1", finished: true });
  });

  it("stops polling a run that ended without a final event", async () => {
    vi.spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(streamOf([frame(ev(1, "run_started", { question: "q" }))]))
      .mockResolvedValueOnce(new Response("[]", { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ status: "failed" }), { status: 200 }));
    const result = await streamRun("/api/v1/ask", {}, () => {}, { sleep: async () => {} });
    expect(result.finished).toBe(false);
  });

  it("restarts the backoff when a poll brings events", async () => {
    const quiet = () => new Response("[]", { status: 200 });
    const running = () => new Response(JSON.stringify({ status: "running" }), { status: 200 });
    vi.spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(streamOf([frame(ev(1, "run_started", { question: "q" }))]))
      .mockResolvedValueOnce(quiet())
      .mockResolvedValueOnce(running())
      .mockResolvedValueOnce(quiet())
      .mockResolvedValueOnce(running())
      .mockResolvedValueOnce(new Response(JSON.stringify([ev(2, "plan", { steps: [] })]), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify([ev(3, "run_finished", { status: "done", steps: 0, tokens: 0 })]), { status: 200 }));
    const sleeps: number[] = [];
    await streamRun("/api/v1/ask", {}, () => {}, { sleep: async (ms) => void sleeps.push(ms) });
    expect(sleeps).toEqual([1000, 2000, 1000]);
  });

  it("ignores ping comments", () => {
    const { events } = parseSSE(": ping\n\n" + frame(ev(1, "run_started", { question: "q" })), "");
    expect(events.map((e) => e.seq)).toEqual([1]);
  });
});
