"use client";

import { ThumbsDown, ThumbsUp } from "lucide-react";
import { useState } from "react";

import { Button, inputClass, labelClass } from "@/components/ui";
import { api } from "@/lib/api";

export const REASONS = {
  wrong_number: "A number is wrong",
  wrong_source: "It cites the wrong source",
  incomplete: "Something important is missing",
  not_relevant: "It doesn't answer the question",
  other: "Something else",
} as const;
type Reason = keyof typeof REASONS;

/** A vote on one answer. Thumbs down asks why; the vote goes to the team admin's queue. */
export function Feedback({ runId }: { runId: string }) {
  const [vote, setVote] = useState<"up" | "down" | null>(null);
  const [reason, setReason] = useState<Reason>("wrong_number");
  const [note, setNote] = useState("");
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function send(rating: "up" | "down") {
    setError(null);
    try {
      await api(`/api/v1/runs/${runId}/feedback`, {
        method: "POST",
        json: rating === "up" ? { rating } : { rating, reason, note: note.trim() || null },
      });
      setSent(true);
    } catch {
      setError("Couldn't send your feedback. Try again.");
    }
  }

  if (sent) {
    return (
      <p role="status" className="mt-3 text-xs text-ink-3">
        {vote === "down" ? "Thanks — sent to your team's review queue." : "Thanks for the feedback."}
      </p>
    );
  }
  const toggle = (on: boolean) =>
    `inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-xs font-semibold ${on ? "border-ink bg-ink text-sheet" : "border-rule text-ink-3 hover:border-ink-3 hover:text-ink"}`;
  return (
    <div className="mt-3">
      <div role="group" aria-label="Was this answer helpful?" className="flex items-center gap-2">
        <span className="text-xs text-ink-3">Helpful?</span>
        <button
          type="button"
          aria-pressed={vote === "up"}
          className={toggle(vote === "up")}
          onClick={() => {
            setVote("up");
            void send("up");
          }}
        >
          <ThumbsUp size={13} aria-hidden="true" /> Yes
        </button>
        <button type="button" aria-pressed={vote === "down"} className={toggle(vote === "down")} onClick={() => setVote("down")}>
          <ThumbsDown size={13} aria-hidden="true" /> No
        </button>
      </div>
      {vote === "down" && (
        <form
          className="mt-3 max-w-md space-y-3 rounded-md border border-rule bg-desk p-3 text-sm"
          onSubmit={(e) => {
            e.preventDefault();
            void send("down");
          }}
        >
          <fieldset>
            <legend className={labelClass}>What was wrong?</legend>
            <div className="mt-1.5 space-y-1">
              {(Object.keys(REASONS) as Reason[]).map((r) => (
                <label key={r} className="flex items-center gap-2 text-ink-2">
                  <input type="radio" name="feedback-reason" value={r} checked={reason === r} onChange={() => setReason(r)} />
                  {REASONS[r]}
                </label>
              ))}
            </div>
          </fieldset>
          <div>
            <label htmlFor={`feedback-note-${runId}`} className={labelClass}>
              Note (optional)
            </label>
            <textarea id={`feedback-note-${runId}`} maxLength={1000} rows={2} value={note} onChange={(e) => setNote(e.target.value)} className={inputClass} />
          </div>
          <p className="text-xs text-ink-3">Your team&apos;s admin sees the question and answer you rate.</p>
          {error && (
            <p role="alert" className="text-xs text-strike">
              {error}
            </p>
          )}
          <Button type="submit" size="sm">
            Send
          </Button>
        </form>
      )}
    </div>
  );
}
