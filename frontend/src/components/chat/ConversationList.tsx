"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";

import { api } from "@/lib/api";
import type { Conversation } from "@/lib/types";

export function ConversationList({ activeId }: { activeId: string | null }) {
  const qc = useQueryClient();
  const list = useQuery({ queryKey: ["conversations"], queryFn: () => api<Conversation[]>("/api/v1/conversations") });
  const remove = useMutation({
    mutationFn: (id: string) => api(`/api/v1/conversations/${id}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["conversations"] }),
  });
  return (
    <nav aria-label="Conversations" className="space-y-1 text-sm">
      <Link href="/chat" className="block rounded-md bg-slate-900 px-3 py-2 text-center font-medium text-white">
        New question
      </Link>
      {list.data?.length === 0 && <p className="px-2 py-3 text-slate-500">No conversations yet.</p>}
      <ul>
        {list.data?.map((c) => (
          <li key={c.id} className="group flex items-center">
            <Link
              href={`/chat/${c.id}`}
              aria-current={c.id === activeId ? "page" : undefined}
              className={`flex-1 truncate rounded-md px-3 py-2 ${c.id === activeId ? "bg-slate-200" : "hover:bg-slate-100"}`}
            >
              {c.title}
            </Link>
            <button
              type="button"
              aria-label={`Delete conversation ${c.title}`}
              onClick={() => confirm("Delete this conversation?") && remove.mutate(c.id)}
              className="invisible px-2 text-slate-400 hover:text-red-700 group-hover:visible focus:visible"
            >
              ×
            </button>
          </li>
        ))}
      </ul>
    </nav>
  );
}
