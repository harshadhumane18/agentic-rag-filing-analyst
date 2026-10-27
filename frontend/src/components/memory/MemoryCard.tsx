"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { ApiError, api } from "@/lib/api";

/** "Remember that ..." in chat: nothing is saved until the user confirms here. */
export function MemoryCard({ content }: { content: string }) {
  const qc = useQueryClient();
  const [text, setText] = useState(content);
  const [state, setState] = useState<"open" | "busy" | "saved" | "dismissed">("open");
  const [error, setError] = useState<string | null>(null);

  async function save() {
    setState("busy");
    setError(null);
    try {
      await api("/api/v1/memories", { method: "POST", json: { content: text } });
      setState("saved");
      qc.invalidateQueries({ queryKey: ["memories"] });
    } catch (err) {
      setState("open");
      setError(err instanceof ApiError ? err.message : "Couldn't save the memory.");
    }
  }

  if (state === "dismissed") return <p className="text-sm text-slate-500">Not saved.</p>;
  return (
    <div role="group" aria-label="Save to memory" className="rounded-lg border border-slate-200 bg-white p-4 text-sm">
      {state === "saved" ? (
        <p>Saved to your memory. You can delete it any time on the Memory page.</p>
      ) : (
        <>
          <label htmlFor="memory-text" className="font-medium">
            Save this to your memory?
          </label>
          <textarea id="memory-text" value={text} maxLength={500} onChange={(e) => setText(e.target.value)} rows={2} className="mt-2 w-full rounded-md border border-slate-300 p-2" />
          <div className="mt-2 flex gap-2">
            <button type="button" disabled={state === "busy" || !text.trim()} onClick={save} className="rounded-md bg-slate-900 px-3 py-1.5 text-white disabled:opacity-50">
              Save memory
            </button>
            <button type="button" onClick={() => setState("dismissed")} className="rounded-md border border-slate-300 px-3 py-1.5">
              Dismiss
            </button>
          </div>
        </>
      )}
      {error && <p role="alert" className="mt-2 text-red-700">{error}</p>}
    </div>
  );
}
