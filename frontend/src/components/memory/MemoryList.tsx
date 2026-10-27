"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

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
    <div className="space-y-4">
      <form
        className="flex gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (draft.trim()) add.mutate(draft.trim());
        }}
      >
        <label htmlFor="new-memory" className="sr-only">
          New memory
        </label>
        <input id="new-memory" value={draft} maxLength={500} onChange={(e) => setDraft(e.target.value)} placeholder="e.g. I cover US banks; show figures in billions" className="flex-1 rounded-md border border-slate-300 px-3 py-2 text-sm" />
        <button type="submit" disabled={add.isPending || !draft.trim()} className="rounded-md bg-slate-900 px-3 py-2 text-sm text-white disabled:opacity-50">
          Add
        </button>
      </form>
      {add.error && (
        <p role="alert" className="text-sm text-red-700">
          {add.error instanceof ApiError ? add.error.message : "Couldn't save the memory."}
        </p>
      )}
      {memories.data?.length === 0 && <p className="text-sm text-slate-500">No saved memories.</p>}
      <ul className="divide-y divide-slate-100 rounded-lg border border-slate-200 bg-white text-sm">
        {memories.data?.map((m) => (
          <li key={m.id} className="flex items-start justify-between gap-4 px-4 py-3">
            <div>
              <p>{m.content}</p>
              <p className="text-xs text-slate-500">Saved {new Date(m.created_at).toLocaleDateString()}</p>
            </div>
            <button
              type="button"
              onClick={() => {
                if (window.confirm("Delete this memory permanently?")) remove.mutate(m.id);
              }}
              className="text-red-700 underline"
              aria-label={`Delete memory: ${m.content}`}
            >
              Delete
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
