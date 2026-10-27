import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import { ApprovalCard } from "@/components/chat/ApprovalCard";
import { SourcePanel } from "@/components/chat/SourcePanel";
import type { AgentEvent } from "@/lib/types";

const wrap = (ui: ReactNode) =>
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>);
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

describe("SourcePanel", () => {
  it("highlights the cited span inside the passage and labels team notes", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      json(200, { id: "c1", document_id: "d", document_title: "Margin thesis", source_kind: "team_note", label: "Team note", kind: "text", text: "Intro. Services margin above 74%. Outro.", char_start: 100, char_end: 140, filing_accession: null }),
    );
    wrap(<SourcePanel source={{ kind: "chunk", chunk_id: "c1", document_id: "d", char_start: 107, char_end: 133, source_kind: "team_note" }} onClose={() => {}} onOpen={() => {}} />);
    expect(await screen.findByText("Services margin above 74%.")).toHaveProperty("tagName", "MARK");
    expect(screen.getAllByText(/team note/i).length).toBeGreaterThan(0);
  });

  it("shows an XBRL fact as a table", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      json(200, { id: "f1", ticker: "AAPL", concept: "Revenues", unit: "USD", value: "391035000000", period_start: "2023-10-01", period_end: "2024-09-28", fiscal_year: 2024, fiscal_period: "FY", form: "10-K", accession: "0000320193-24-000123", filed: "2024-11-01" }),
    );
    wrap(<SourcePanel source={{ kind: "fact", fact_id: "f1", concept: "Revenues", company_cik: "1", period_end: "2024-09-28", value: "391035000000", unit: "USD", filing_accession: "a" }} onClose={() => {}} onOpen={() => {}} />);
    expect(await screen.findByRole("table")).toHaveTextContent("391,035,000,000");
    expect(screen.getByRole("table")).toHaveTextContent("AAPL");
  });

  it("source viewer shows 404 as unavailable", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(json(404, { error: { code: "not_found", message: "source not found" } }));
    wrap(<SourcePanel source={{ kind: "chunk", chunk_id: "gone", document_id: "d", char_start: 0, char_end: 1, source_kind: "team_note" }} onClose={() => {}} onOpen={() => {}} />);
    expect(await screen.findByText(/source no longer available/i)).toBeInTheDocument();
  });
});

describe("ApprovalCard", () => {
  const event = (inline: boolean) =>
    ({ type: "approval_required", run_id: "r", seq: 5, ts: "t", approval_id: "a1", tool: "ingest_company", args: { ticker: "F" }, inline }) as AgentEvent & { type: "approval_required" };

  it("analyst sees no approval actions", () => {
    wrap(<ApprovalCard event={event(false)} onDecided={() => {}} />);
    expect(screen.getByText(/sent to your team admin/i)).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("admin approve calls approve, then resumes the run with the job", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(json(200, { id: "a1", status: "approved", job_id: "j9" }));
    const onDecided = vi.fn();
    wrap(<ApprovalCard event={event(true)} onDecided={onDecided} />);
    await userEvent.click(screen.getByRole("button", { name: /approve/i }));
    expect(String(fetchSpy.mock.calls[0][0])).toBe("/api/v1/approvals/a1/approve");
    expect(onDecided).toHaveBeenCalledWith(true, "j9");
  });
});
