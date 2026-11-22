import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import { NoteUpload } from "@/components/notes/NoteUpload";
import { NotesList } from "@/components/notes/NotesList";
import { ReviewSession } from "@/components/review/ReviewSession";
import { ApiKeys } from "@/components/team/ApiKeys";

const wrap = (ui: ReactNode) =>
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>);
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
const url = (c: unknown[]) => String(c[0]);

describe("NoteUpload", () => {
  it("pre-fills suggested tags and uploads only after the user confirms", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) =>
      String(input).endsWith("/suggest-tags") ? json(200, { company: "AAPL", fiscal_year: 2024 }) : json(202, { id: "n1", status: "pending" }),
    );
    const user = userEvent.setup();
    wrap(<NoteUpload />);
    const file = new File(["Apple services margin thesis for FY2024"], "aapl-thesis.md", { type: "text/markdown" });
    await user.upload(screen.getByLabelText(/note file/i), file);
    expect(await screen.findByDisplayValue("AAPL")).toBeInTheDocument();
    expect(screen.getByDisplayValue("2024")).toBeInTheDocument();
    expect(screen.getByDisplayValue("aapl-thesis")).toBeInTheDocument();
    expect(fetchSpy.mock.calls.filter((c) => url(c) === "/api/v1/notes")).toHaveLength(0); // not yet
    await user.click(screen.getByRole("button", { name: /upload note/i }));
    await waitFor(() => expect(fetchSpy.mock.calls.filter((c) => url(c) === "/api/v1/notes")).toHaveLength(1));
    const form = fetchSpy.mock.calls.find((c) => url(c) === "/api/v1/notes")![1]!.body as FormData;
    expect([form.get("company"), form.get("fiscal_year"), form.get("title")]).toEqual(["AAPL", "2024", "aapl-thesis"]);
  });
});

describe("NotesList", () => {
  it("shows processing, PII and injection-flag status", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      json(200, [
        { id: "1", title: "Pending note", filename: "a.md", company_cik: "1", fiscal_year: 2024, status: "pending", pii_redactions: 0, injection_flagged: false, injection_reasons: [], error: null, created_at: "2026-10-28T00:00:00Z" },
        { id: "2", title: "Flagged note", filename: "b.md", company_cik: "1", fiscal_year: null, status: "ready", pii_redactions: 2, injection_flagged: true, injection_reasons: ["ignore previous instructions"], error: null, created_at: "2026-10-28T00:00:00Z" },
      ]),
    );
    wrap(<NotesList />);
    expect(await screen.findByText(/processing/i)).toBeInTheDocument();
    expect(screen.getByText(/2 PII redactions/i)).toBeInTheDocument();
    expect(screen.getByText(/possible prompt injection/i)).toHaveAttribute("title", "ignore previous instructions");
  });
});

describe("ApiKeys", () => {
  it("shows a new key once, then only its prefix", async () => {
    let created = false;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (_input, init) => {
      if (init?.method === "POST") {
        created = true;
        return json(201, { id: "k1", name: "mcp", prefix: "fa_abc", key: "fa_abc.SECRET" });
      }
      return json(200, created ? [{ id: "k1", name: "mcp", prefix: "fa_abc", created_at: "2026-10-28T00:00:00Z", last_used_at: null, revoked: false }] : []);
    });
    const user = userEvent.setup();
    wrap(<ApiKeys />);
    await user.type(await screen.findByLabelText(/key name/i), "mcp");
    await user.click(screen.getByRole("button", { name: /create key/i }));
    expect(await screen.findByText("fa_abc.SECRET")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /i've copied it/i }));
    expect(screen.queryByText("fa_abc.SECRET")).not.toBeInTheDocument();
    expect(await screen.findByText(/fa_abc…/)).toBeInTheDocument();
  });
});

describe("ReviewSession", () => {
  it("walks the sample, submits labels and shows progress", async () => {
    const item = (id: string) => ({
      question_id: id, type: "lookup", question: `Question ${id}?`, expected: { kind: "numeric", value: "1" },
      answer: { answer_markdown: `Answer ${id}`, claims: [], confidence: 1, abstained: false, abstain_reason: null, as_of: null },
      system_correct: true, judge_rationale: null, human_label: null, note: null,
    });
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const u = String(input);
      if (u.includes("review-sample")) return json(200, [item("lookup-001"), item("lookup-002")]);
      if (u.endsWith("/labels")) return json(200, { ok: true });
      if (u.endsWith("/agreement")) return json(200, { n: 2, agreement: 0.5, kappa: 0 });
      return json(200, []);
    });
    const user = userEvent.setup();
    wrap(<ReviewSession runId="run1" />);
    expect(await screen.findByText("Question lookup-001?")).toBeInTheDocument();
    expect(screen.getByText(/1 of 2/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /^correct$/i }));
    expect(await screen.findByText("Question lookup-002?")).toBeInTheDocument();
    await user.type(screen.getByLabelText(/note/i), "wrong year");
    await user.click(screen.getByRole("button", { name: /^wrong$/i }));
    const labels = fetchSpy.mock.calls.filter((c) => url(c).endsWith("/labels")).map((c) => JSON.parse(String(c[1]!.body)));
    expect(labels).toEqual([
      { question_id: "lookup-001", label: "correct", note: null },
      { question_id: "lookup-002", label: "wrong", note: "wrong year" },
    ]);
    expect(await screen.findByText(/agreement/i)).toHaveTextContent("50%");
  });

  it("offers the 40-answer judge calibration sample", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async () => json(200, []));
    const user = userEvent.setup();
    wrap(<ReviewSession runId="run1" />);
    await user.click(await screen.findByRole("button", { name: /judge calibration/i }));
    expect(fetchSpy.mock.calls.map(url).some((u) => u.includes("review-sample?n=40&types=narrative,team_note"))).toBe(true);
    expect(screen.getByRole("button", { name: /judge calibration/i })).toHaveAttribute("aria-pressed", "true");
  });
});
