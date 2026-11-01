"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";
import Link from "next/link";

import { api } from "@/lib/api";
import type { Conversation } from "@/lib/types";

function when(iso: string): string {
  const d = new Date(iso);
  const today = new Date();
  return d.toDateString() === today.toDateString()
    ? d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
    : d.toLocaleDateString([], { month: "short", day: "numeric" });
}

export function ConversationList({ activeId }: { activeId: string | null }) {
  const qc = useQueryClient();
  const list = useQuery({ queryKey: ["conversations"], queryFn: () => api<Conversation[]>("/api/v1/conversations") });
  const remove = useMutation({
    mutationFn: (id: string) => api(`/api/v1/conversations/${id}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["conversations"] }),
  });
  return (
    <nav aria-label="Conversations" className="text-sm">
      <Link
        href="/chat"
        className="mb-4 flex h-10 items-center justify-center gap-2 rounded-md border border-rule-strong bg-sheet font-semibold text-ink shadow-sheet transition-colors duration-150 hover:border-ink"
      >
        <Plus size={16} strokeWidth={2.4} aria-hidden="true" />
        New question
      </Link>
      <h2 className="mb-1.5 px-2 text-xs font-semibold text-ink-3">Your conversations</h2>
      {list.isLoading && (
        <div aria-hidden="true" className="space-y-2 px-2">
          <div className="skeleton-line h-3 w-4/5 rounded" />
          <div className="skeleton-line h-3 w-3/5 rounded" />
        </div>
      )}
      {list.data?.length === 0 && <p className="px-2 py-2 text-ink-3">Questions you ask are kept here, private to you.</p>}
      <ul className="space-y-0.5">
        {list.data?.map((c) => {
          const active = c.id === activeId;
          return (
            <li key={c.id} className="group relative flex items-center">
              <Link
                href={`/chat/${c.id}`}
                aria-current={active ? "page" : undefined}
                className={`block min-w-0 flex-1 rounded-md py-2 pl-2.5 pr-8 transition-colors duration-150 ${
                  active ? "bg-sheet font-semibold text-ink shadow-sheet" : "text-ink-2 hover:bg-sheet/60 hover:text-ink"
                }`}
              >
                <span className="line-clamp-2 leading-snug">{c.title}</span>
                <span className="mt-0.5 block text-[11px] font-normal text-ink-3">{when(c.updated_at)}</span>
              </Link>
              <button
                type="button"
                aria-label={`Delete conversation ${c.title}`}
                onClick={() => confirm("Delete this conversation?") && remove.mutate(c.id)}
                className="absolute right-1 top-1.5 rounded p-1 text-ink-3 opacity-0 transition-opacity duration-150 hover:bg-strike-soft hover:text-strike focus:opacity-100 group-hover:opacity-100"
              >
                <Trash2 size={14} strokeWidth={2} aria-hidden="true" />
              </button>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
