"use client";

import { useState, type FormEvent } from "react";

export function AskBox({ busy, onAsk }: { busy: boolean; onAsk: (question: string) => void }) {
  const [q, setQ] = useState("");
  function submit(e: FormEvent) {
    e.preventDefault();
    const question = q.trim();
    if (!question || busy) return;
    onAsk(question);
    setQ("");
  }
  return (
    <form onSubmit={submit} className="flex gap-2">
      <label htmlFor="question" className="sr-only">
        Ask about a company&apos;s filings
      </label>
      <textarea
        id="question"
        rows={2}
        maxLength={2000}
        value={q}
        onChange={(e) => setQ(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey) submit(e);
        }}
        placeholder="e.g. What was Apple's operating margin in fiscal 2024?"
        className="flex-1 resize-none rounded-md border border-slate-300 px-3 py-2"
      />
      <button
        type="submit"
        disabled={busy || !q.trim()}
        className="self-end rounded-md bg-slate-900 px-4 py-2 font-medium text-white disabled:opacity-50"
      >
        {busy ? "Working…" : "Ask"}
      </button>
    </form>
  );
}
