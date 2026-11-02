import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import { Feedback } from "@/components/chat/Feedback";
import { FeedbackQueue } from "@/components/team/FeedbackQueue";

const wrap = (ui: ReactNode) =>
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>);
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

describe("Feedback", () => {
  it("asks why on thumbs down and sends once", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(json(200, { run_id: "r1", rating: "down" }));
    const user = userEvent.setup();
    wrap(<Feedback runId="r1" />);
    await user.click(screen.getByRole("button", { name: /no/i }));
    expect(fetchSpy).not.toHaveBeenCalled(); // nothing sent until the reason is chosen
    await user.click(screen.getByLabelText(/doesn't answer the question/i));
    await user.type(screen.getByLabelText(/note/i), "asked about FY2023");
    await user.click(screen.getByRole("button", { name: /send/i }));
    expect(await screen.findByRole("status")).toHaveTextContent(/review queue/i);
    expect(fetchSpy).toHaveBeenCalledTimes(1);
    expect(String(fetchSpy.mock.calls[0][0])).toBe("/api/v1/runs/r1/feedback");
    expect(JSON.parse(String(fetchSpy.mock.calls[0][1]!.body))).toEqual({ rating: "down", reason: "not_relevant", note: "asked about FY2023" });
  });

  it("sends a thumbs up at once", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(json(200, { run_id: "r1", rating: "up" }));
    const user = userEvent.setup();
    wrap(<Feedback runId="r1" />);
    await user.click(screen.getByRole("button", { name: /yes/i }));
    expect(await screen.findByRole("status")).toHaveTextContent(/thanks/i);
    expect(JSON.parse(String(fetchSpy.mock.calls[0][1]!.body))).toEqual({ rating: "up" });
  });
});

describe("FeedbackQueue", () => {
  it("lists the team's unhelpful answers with their reason", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      json(200, [{ run_id: "r1", question: "What was Apple's revenue?", answer: "$383B", rating: "down", reason: "wrong_number", note: "that's FY2023", created_at: "2026-11-02T00:00:00Z" }]),
    );
    wrap(<FeedbackQueue />);
    expect(await screen.findByText("What was Apple's revenue?")).toBeInTheDocument();
    expect(screen.getByText(/a number is wrong/i)).toHaveTextContent("that's FY2023");
  });
});
