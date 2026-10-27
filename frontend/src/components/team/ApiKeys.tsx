"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { ApiError, api } from "@/lib/api";

type Key = { id: string; name: string; prefix: string; created_at: string; last_used_at: string | null; revoked: boolean };

export function ApiKeys() {
  const qc = useQueryClient();
  const keys = useQuery({ queryKey: ["api-keys"], queryFn: () => api<Key[]>("/api/v1/api-keys") });
  const [name, setName] = useState("");
  const [fresh, setFresh] = useState<string | null>(null); // shown exactly once
  const [error, setError] = useState<string | null>(null);
  const revoke = useMutation({
    mutationFn: (id: string) => api(`/api/v1/api-keys/${id}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["api-keys"] }),
  });

  async function create(e: FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      const k = await api<{ key: string }>("/api/v1/api-keys", { method: "POST", json: { name } });
      setFresh(k.key);
      setName("");
      await qc.invalidateQueries({ queryKey: ["api-keys"] });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't create the key.");
    }
  }

  return (
    <section aria-labelledby="keys-title" className="space-y-3 rounded-lg border border-slate-200 bg-white p-4 text-sm">
      <h2 id="keys-title" className="font-semibold">API keys</h2>
      <p className="text-slate-600">For the MCP server and scripts. A key acts as an analyst of this team.</p>
      <form onSubmit={create} className="flex items-end gap-2">
        <div>
          <label htmlFor="key-name" className="block font-medium">Key name</label>
          <input id="key-name" required maxLength={100} value={name} onChange={(e) => setName(e.target.value)} className="mt-1 rounded border border-slate-300 px-2 py-1" />
        </div>
        <button type="submit" className="rounded-md bg-slate-900 px-3 py-1.5 text-white">Create key</button>
      </form>
      {fresh && (
        <div role="status" className="rounded border border-green-200 bg-green-50 p-3">
          <p className="font-medium">Copy this key now. It won&apos;t be shown again.</p>
          <code className="mt-1 block break-all rounded bg-white p-2">{fresh}</code>
          <div className="mt-2 flex gap-2">
            <button type="button" onClick={() => navigator.clipboard?.writeText(fresh)} className="rounded border border-slate-300 px-2 py-1">Copy</button>
            <button type="button" onClick={() => setFresh(null)} className="rounded border border-slate-300 px-2 py-1">I&apos;ve copied it</button>
          </div>
        </div>
      )}
      {error && <p role="alert" className="text-red-700">{error}</p>}
      <ul className="divide-y divide-slate-100">
        {keys.data?.map((k) => (
          <li key={k.id} className="flex items-center gap-3 py-2">
            <span className="font-medium">{k.name}</span>
            <code className="text-slate-500">{k.prefix}…</code>
            <span className="text-xs text-slate-500">{k.last_used_at ? `used ${new Date(k.last_used_at).toLocaleDateString()}` : "never used"}</span>
            {k.revoked ? (
              <span className="ml-auto text-xs text-slate-500">revoked</span>
            ) : (
              <button type="button" onClick={() => revoke.mutate(k.id)} className="ml-auto text-xs text-red-700">Revoke</button>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
