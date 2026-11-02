"use client";

import { useQuery } from "@tanstack/react-query";

import { REASONS } from "@/components/chat/Feedback";
import { api } from "@/lib/api";

type Item = { run_id: string; question: string; answer: string | null; rating: string; reason: keyof typeof REASONS | null; note: string | null; created_at: string };

/** Answers the team marked unhelpful, newest first (admins only; the server enforces it). */
export function FeedbackQueue() {
  const items = useQuery({ queryKey: ["feedback"], queryFn: () => api<Item[]>("/api/v1/feedback?rating=down") });
  return (
    <section aria-labelledby="feedback-title" className="rounded-lg border border-rule bg-sheet text-sm shadow-sheet">
      <h2 id="feedback-title" className="border-b border-rule px-5 py-4 text-[15px] font-bold">
        Answers marked unhelpful
      </h2>
      {items.data && items.data.length === 0 && <p className="px-5 py-4 text-ink-3">Nothing marked unhelpful yet.</p>}
      {items.data && items.data.length > 0 && (
        <ul className="divide-y divide-rule">
          {items.data.map((i) => (
            <li key={i.run_id + i.created_at} className="space-y-1 px-5 py-3">
              <p className="font-semibold text-ink">{i.question}</p>
              {i.answer && <p className="line-clamp-2 text-ink-3">{i.answer}</p>}
              <p className="text-xs text-ink-2">
                {i.reason ? REASONS[i.reason] : "No reason given"}
                {i.note && <span className="text-ink-3"> · “{i.note}”</span>}
                <span className="text-ink-3"> · {new Date(i.created_at).toLocaleDateString()}</span>
              </p>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
