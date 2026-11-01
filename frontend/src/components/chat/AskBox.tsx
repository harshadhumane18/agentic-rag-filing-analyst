"use client";

import { ArrowUp, LoaderCircle } from "lucide-react";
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
    <form
      onSubmit={submit}
      className="rounded-lg border border-rule-strong bg-sheet p-2 shadow-lift transition-colors duration-150 focus-within:border-note focus-within:ring-2 focus-within:ring-note/20"
    >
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
        placeholder="Ask about a company's filings, e.g. What was Apple's operating margin in fiscal 2024?"
        className="block w-full resize-none bg-transparent px-2 py-1.5 text-[15px] leading-relaxed text-ink focus:outline-none"
      />
      <div className="flex items-center justify-between gap-3 px-2 pt-1">
        <p className="hidden text-xs text-ink-3 sm:block">Enter to ask · Shift+Enter for a new line · every figure is checked against its source</p>
        <button
          type="submit"
          disabled={busy || !q.trim()}
          className="ml-auto inline-flex h-9 items-center gap-1.5 rounded-md bg-ink px-4 text-sm font-semibold text-white transition-colors duration-150 hover:bg-[#262f3c] disabled:cursor-not-allowed disabled:opacity-40"
        >
          {busy ? <LoaderCircle size={15} className="animate-spin" aria-hidden="true" /> : <ArrowUp size={15} strokeWidth={2.4} aria-hidden="true" />}
          {busy ? "Working…" : "Ask"}
        </button>
      </div>
    </form>
  );
}
