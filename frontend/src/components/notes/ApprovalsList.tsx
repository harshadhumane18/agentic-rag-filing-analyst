"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { Button } from "@/components/ui";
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
    <section id="approvals" aria-labelledby="approvals-title" className="rounded-lg border border-rule bg-sheet p-5 text-sm shadow-sheet">
      <h2 id="approvals-title" className="text-[15px] font-bold">Pending approvals</h2>
      <p className="mt-1 text-ink-2">Requests from your analysts to add a company to the corpus.</p>
      {list.data?.length === 0 && <p className="mt-3 text-ink-3">Nothing waiting.</p>}
      <ul className="mt-3 divide-y divide-rule">
        {list.data?.map((a) => (
          <li key={a.id} className="flex flex-wrap items-center gap-2 py-2.5">
            <span className="flex-1">
              Add <strong>{String(a.args.ticker)}</strong> to the corpus <span className="block text-xs text-ink-3">{new Date(a.created_at).toLocaleString()}</span>
            </span>
            <Button size="sm" onClick={() => decide.mutate({ id: a.id, approve: true })}>Approve</Button>
            <Button size="sm" variant="secondary" onClick={() => decide.mutate({ id: a.id, approve: false })}>Reject</Button>
          </li>
        ))}
      </ul>
    </section>
  );
}
