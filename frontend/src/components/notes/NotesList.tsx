"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileText, ShieldAlert, Trash2 } from "lucide-react";

import { Tag } from "@/components/ui";
import { api } from "@/lib/api";

type Note = {
  id: string;
  title: string;
  filename: string;
  fiscal_year: number | null;
  status: "pending" | "ready" | "failed";
  pii_redactions: number;
  injection_flagged: boolean;
  injection_reasons: string[];
  error: string | null;
  created_at: string;
};

const STATUS = {
  pending: ["Processing", "caution"],
  ready: ["Searchable", "tick"],
  failed: ["Failed", "strike"],
} as const;

export function NotesList() {
  const qc = useQueryClient();
  const notes = useQuery({
    queryKey: ["notes"],
    queryFn: () => api<Note[]>("/api/v1/notes"),
    refetchInterval: (q) => (q.state.data?.some((n) => n.status === "pending") ? 5_000 : false),
  });
  const remove = useMutation({
    mutationFn: (id: string) => api(`/api/v1/notes/${id}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["notes"] }),
  });
  if (notes.isLoading) {
    return (
      <div aria-hidden="true" className="space-y-2 rounded-lg border border-rule bg-sheet p-5 shadow-sheet">
        <div className="skeleton-line h-3.5 w-2/3 rounded" />
        <div className="skeleton-line h-3.5 w-1/2 rounded" />
      </div>
    );
  }
  if (notes.data?.length === 0) {
    return (
      <p className="rounded-lg border border-dashed border-rule-strong px-5 py-8 text-sm text-ink-2">
        No notes yet. Upload a thesis or call notes and ask about them in chat: answers will cite the note and mark it as your team&apos;s view.
      </p>
    );
  }
  return (
    <ul className="divide-y divide-rule rounded-lg border border-rule bg-sheet text-sm shadow-sheet">
      {notes.data?.map((n) => {
        const [label, tone] = STATUS[n.status];
        return (
          <li key={n.id} className="flex gap-3 px-5 py-4">
            <FileText size={18} strokeWidth={1.8} aria-hidden="true" className="mt-0.5 shrink-0 text-ink-3" />
            <div className="min-w-0 flex-1">
              <p className="flex flex-wrap items-baseline gap-x-2">
                <span className="font-semibold text-ink">{n.title}</span>
                <span className="text-xs text-ink-3">
                  {n.filename}
                  {n.fiscal_year && ` · FY${n.fiscal_year}`} · {new Date(n.created_at).toLocaleDateString()}
                </span>
              </p>
              <p className="mt-1.5 flex flex-wrap items-center gap-1.5">
                <Tag tone={tone} title={n.error ?? undefined}>
                  {label}
                </Tag>
                {n.pii_redactions > 0 && <Tag>{n.pii_redactions} PII redactions</Tag>}
                {n.injection_flagged && (
                  <Tag tone="caution" title={n.injection_reasons.join("; ")}>
                    <ShieldAlert size={12} strokeWidth={2.2} aria-hidden="true" />
                    Possible prompt injection (searchable, shown flagged)
                  </Tag>
                )}
              </p>
            </div>
            <button
              type="button"
              aria-label={`Delete note ${n.title}`}
              onClick={() => confirm(`Delete "${n.title}"?`) && remove.mutate(n.id)}
              className="h-8 shrink-0 rounded-md p-1.5 text-ink-3 transition-colors duration-150 hover:bg-strike-soft hover:text-strike"
            >
              <Trash2 size={16} strokeWidth={1.9} aria-hidden="true" />
            </button>
          </li>
        );
      })}
    </ul>
  );
}
