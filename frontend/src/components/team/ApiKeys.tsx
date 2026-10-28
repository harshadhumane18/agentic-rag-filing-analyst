"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { Button, buttonClass, inputClass, labelClass } from "@/components/ui";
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
    <section aria-labelledby="keys-title" className="space-y-4 rounded-lg border border-rule bg-sheet p-5 text-sm shadow-sheet">
      <h2 id="keys-title" className="text-[15px] font-bold">API keys</h2>
      <p className="-mt-2 text-ink-2">For the MCP server and scripts. A key acts as an analyst of this team.</p>
      <form onSubmit={create} className="flex flex-wrap items-end gap-3">
        <div>
          <label htmlFor="key-name" className={labelClass}>Key name</label>
          <input id="key-name" required maxLength={100} value={name} onChange={(e) => setName(e.target.value)} className={`${inputClass} mt-1.5 w-64`} />
        </div>
        <button type="submit" className={buttonClass("primary")}>Create key</button>
      </form>
      {fresh && (
        <div role="status" className="rounded-md border border-tick/30 bg-tick-soft p-4">
          <p className="font-semibold text-ink">Copy this key now. It won&apos;t be shown again.</p>
          <code className="mt-2 block break-all rounded-md border border-rule bg-sheet p-2.5 font-mono text-[12px]">{fresh}</code>
          <div className="mt-3 flex gap-2">
            <Button size="sm" variant="secondary" onClick={() => navigator.clipboard?.writeText(fresh)}>Copy</Button>
            <Button size="sm" variant="secondary" onClick={() => setFresh(null)}>I&apos;ve copied it</Button>
          </div>
        </div>
      )}
      {error && <p role="alert" className="text-strike">{error}</p>}
      <ul className={`divide-y divide-rule ${keys.data?.length ? "border-t border-rule" : ""}`}>
        {keys.data?.map((k) => (
          <li key={k.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2.5">
            <span className="font-semibold text-ink">{k.name}</span>
            <code className="font-mono text-[12px] text-ink-3">{k.prefix}…</code>
            <span className="text-xs text-ink-3">{k.last_used_at ? `used ${new Date(k.last_used_at).toLocaleDateString()}` : "never used"}</span>
            {k.revoked ? (
              <span className="ml-auto text-xs font-semibold text-ink-3">revoked</span>
            ) : (
              <button type="button" onClick={() => revoke.mutate(k.id)} className="ml-auto rounded-md px-2 py-1 text-[13px] font-semibold text-strike hover:bg-strike-soft">Revoke</button>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
