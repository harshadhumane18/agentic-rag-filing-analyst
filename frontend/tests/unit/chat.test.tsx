import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { AnswerView } from "@/components/chat/AnswerView";
import { StepsPanel } from "@/components/chat/StepsPanel";
import type { AgentEvent, Answer } from "@/lib/types";

const fact = { kind: "fact", fact_id: "f1", concept: "Revenues", company_cik: "1", period_end: "2024-09-28", value: "391035000000", unit: "USD", filing_accession: "a" } as const;
const note = { kind: "chunk", chunk_id: "n1", document_id: "d", char_start: 0, char_end: 5, source_kind: "team_note" } as const;
const answer: Answer = {
  answer_markdown: "Revenue was $391.0 billion. [1]\n\nThe team expects upside. [2 · Team note] _(per team note, not verified)_\n\n**Sources**\n[1] XBRL fact Revenues\n[2] Team note",
  claims: [
    { text: "Revenue was $391.0 billion.", kind: "numeric", citations: [fact], verified: true, unverified_note: null },
    { text: "The team expects upside.", kind: "textual", citations: [note], verified: false, unverified_note: "per team note, not verified" },
  ],
  confidence: 0.5, abstained: false, abstain_reason: null, as_of: "latest",
};

describe("AnswerView", () => {
  it("turns citation markers into buttons that open the matching source", async () => {
    const onCite = vi.fn();
    render(<AnswerView answer={answer} onCite={onCite} />);
    await userEvent.click(screen.getAllByRole("button", { name: /source 1/i })[0]);
    expect(onCite).toHaveBeenCalledWith(fact);
    await userEvent.click(screen.getAllByRole("button", { name: /source 2.*team note/i })[0]);
    expect(onCite).toHaveBeenCalledWith(note);
    expect(screen.getByText(/per team note, not verified/i)).toBeInTheDocument();
  });

  it("shows an abstention with its reason, not an empty answer", () => {
    render(<AnswerView answer={{ ...answer, abstained: true, abstain_reason: "insufficient verified evidence", claims: [], answer_markdown: "I can't answer that." }} onCite={() => {}} />);
    expect(screen.getByRole("status")).toHaveTextContent(/insufficient verified evidence/i);
  });
});

describe("StepsPanel", () => {
  const ev = (seq: number, e: object) => ({ run_id: "r", seq, ts: "t", ...e }) as AgentEvent;

  it("shows the plan, tool calls and verification", () => {
    render(
      <StepsPanel
        events={[
          ev(1, { type: "plan", steps: ["Look up revenue", "Compute growth"] }),
          ev(2, { type: "tool_call", name: "get_financial_fact", args: { ticker: "AAPL" } }),
          ev(3, { type: "tool_result", name: "get_financial_fact", ok: true, summary: "1 fact", evidence_ids: ["E1"] }),
          ev(4, { type: "verify", verified: 1, removed: ["A made-up claim."], unverified_notes: [] }),
        ]}
      />,
    );
    expect(screen.getByText("Look up revenue")).toBeInTheDocument();
    expect(screen.getByText(/get_financial_fact/)).toBeInTheDocument();
    expect(screen.getByText("A made-up claim.")).toHaveClass("line-through");
  });

  it("renders 300 events without dropping input", async () => {
    const events = Array.from({ length: 300 }, (_, i) =>
      ev(i + 1, { type: "tool_result", name: "search_documents", ok: true, summary: `result ${i + 1}`, evidence_ids: [] }),
    );
    const start = performance.now();
    render(<StepsPanel events={events} />);
    expect(performance.now() - start).toBeLessThan(1500);
    expect(screen.queryByText(/✓ result 1$/)).not.toBeInTheDocument(); // older steps collapsed
    expect(screen.getByText(/✓ result 300$/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /show 100 earlier steps/i }));
    expect(screen.getByText(/✓ result 1$/)).toBeInTheDocument();
  });
});
