"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bookmark, Trash2 } from "lucide-react";
import { useState } from "react";

import { buttonClass, inputClass } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import type { Memory } from "@/lib/types";

export function MemoryList() {
  const qc = useQueryClient();
  const [draft, setDraft] = useState("");
  const memories = useQuery({ queryKey: ["memories"], queryFn: () => api<Memory[]>("/api/v1/memories") });
  const refresh = () => qc.invalidateQueries({ queryKey: ["memories"] });
  const add = useMutation({
    mutationFn: (content: string) => api("/api/v1/memories", { method: "POST", json: { content } }),
    onSuccess: () => {
      setDraft("");
      refresh();
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) => api(`/api/v1/memories/${id}`, { method: "DELETE" }),
    onSuccess: refresh,
  });

  return (
    <div className="space-y-5">
      <form
        className="flex gap-2 rounded-lg border border-rule bg-sheet p-2 shadow-sheet"
        onSubmit={(e) => {
          e.preventDefault();
          if (draft.trim()) add.mutate(draft.trim());
        }}
      >
        <label htmlFor="new-memory" className="sr-only">
          New memory
        </label>
        <input
          id="new-memory"
          value={draft}
          maxLength={500}
          onChange={(e) => setDraft(e.target.value)}
          placeholder="e.g. I cover US banks; show figures in billions"
          className={`${inputClass} border-transparent hover:border-transparent`}
        />
        <button type="submit" disabled={add.isPending || !draft.trim()} className={buttonClass("primary")}>
          Add
        </button>
      </form>
      {add.error && (
        <p role="alert" className="rounded-md border border-strike/30 bg-strike-soft px-3 py-2 text-sm text-strike">
          {add.error instanceof ApiError ? add.error.message : "Couldn't save the memory."}
        </p>
      )}
      {memories.data?.length === 0 && (
        <p className="rounded-lg border border-dashed border-rule-strong px-5 py-8 text-sm text-ink-2">No saved memories.</p>
      )}
      {!!memories.data?.length && (
        <ul className="divide-y divide-rule rounded-lg border border-rule bg-sheet text-sm shadow-sheet">
          {memories.data.map((m) => (
            <li key={m.id} className="flex items-start gap-3 px-5 py-4">
              <Bookmark size={17} strokeWidth={1.9} aria-hidden="true" className="mt-0.5 shrink-0 text-note" />
              <div className="min-w-0 flex-1">
                <p className="font-serif text-[16px] leading-relaxed text-ink">{m.content}</p>
                <p className="mt-0.5 text-xs text-ink-3">Saved {new Date(m.created_at).toLocaleDateString()}</p>
              </div>
              <button
                type="button"
                onClick={() => {
                  if (window.confirm("Delete this memory permanently?")) remove.mutate(m.id);
                }}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-md px-2 py-1 text-[13px] font-semibold text-ink-3 transition-colors duration-150 hover:bg-strike-soft hover:text-strike"
                aria-label={`Delete memory: ${m.content}`}
              >
                <Trash2 size={14} strokeWidth={2} aria-hidden="true" />
                Delete
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
