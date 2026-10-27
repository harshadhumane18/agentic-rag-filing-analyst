"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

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
  pending: ["Processing", "bg-slate-100 text-slate-700"],
  ready: ["Searchable", "bg-green-100 text-green-800"],
  failed: ["Failed", "bg-red-100 text-red-800"],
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
  if (notes.data?.length === 0) return <p className="text-sm text-slate-500">No notes yet.</p>;
  return (
    <ul className="divide-y divide-slate-100 rounded-lg border border-slate-200 bg-white text-sm">
      {notes.data?.map((n) => {
        const [label, cls] = STATUS[n.status];
        return (
          <li key={n.id} className="flex flex-wrap items-center gap-2 p-3">
            <span className="font-medium">{n.title}</span>
            {n.fiscal_year && <span className="text-slate-500">FY{n.fiscal_year}</span>}
            <span className={`rounded px-1.5 py-0.5 text-xs ${cls}`} title={n.error ?? undefined}>{label}</span>
            {n.pii_redactions > 0 && <span className="rounded bg-slate-100 px-1.5 py-0.5 text-xs">{n.pii_redactions} PII redactions</span>}
            {n.injection_flagged && (
              <span className="rounded bg-amber-100 px-1.5 py-0.5 text-xs text-amber-900" title={n.injection_reasons.join("; ")}>
                Possible prompt injection (searchable, shown flagged)
              </span>
            )}
            <button type="button" onClick={() => confirm(`Delete "${n.title}"?`) && remove.mutate(n.id)} className="ml-auto text-xs text-slate-500 hover:text-red-700">
              Delete
            </button>
          </li>
        );
      })}
    </ul>
  );
}
