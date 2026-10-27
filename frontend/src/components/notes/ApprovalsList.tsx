"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "@/lib/api";

type Approval = { id: string; tool: string; args: Record<string, unknown>; status: string; created_at: string };

export function ApprovalsList() {
  const qc = useQueryClient();
  const list = useQuery({ queryKey: ["approvals"], queryFn: () => api<Approval[]>("/api/v1/approvals?status=pending") });
  const decide = useMutation({
    mutationFn: ({ id, approve }: { id: string; approve: boolean }) =>
      api(`/api/v1/approvals/${id}/${approve ? "approve" : "reject"}`, { method: "POST" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["approvals"] });
      qc.invalidateQueries({ queryKey: ["notifications"] });
    },
  });
  return (
    <section id="approvals" aria-labelledby="approvals-title" className="rounded-lg border border-slate-200 bg-white p-4 text-sm">
      <h2 id="approvals-title" className="font-semibold">Pending approvals</h2>
      {list.data?.length === 0 && <p className="mt-2 text-slate-500">Nothing waiting.</p>}
      <ul className="mt-2 space-y-2">
        {list.data?.map((a) => (
          <li key={a.id} className="flex items-center gap-3">
            <span>
              Add <strong>{String(a.args.ticker)}</strong> to the corpus ({new Date(a.created_at).toLocaleString()})
            </span>
            <button type="button" onClick={() => decide.mutate({ id: a.id, approve: true })} className="rounded bg-slate-900 px-2 py-1 text-white">Approve</button>
            <button type="button" onClick={() => decide.mutate({ id: a.id, approve: false })} className="rounded border border-slate-300 px-2 py-1">Reject</button>
          </li>
        ))}
      </ul>
    </section>
  );
}
