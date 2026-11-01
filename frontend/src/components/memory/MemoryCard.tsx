"use client";

import { useQueryClient } from "@tanstack/react-query";
import { BookmarkPlus, Check } from "lucide-react";
import { useState } from "react";

import { Button, inputClass } from "@/components/ui";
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

  if (state === "dismissed") return <p className="text-sm text-ink-3">Not saved.</p>;
  return (
    <div role="group" aria-label="Save to memory" className="flex gap-3 rounded-md border border-note/30 bg-note-soft p-4 text-sm">
      {state === "saved" ? (
        <Check size={20} strokeWidth={2.2} aria-hidden="true" className="mt-0.5 shrink-0 text-tick" />
      ) : (
        <BookmarkPlus size={20} strokeWidth={1.8} aria-hidden="true" className="mt-0.5 shrink-0 text-note" />
      )}
      <div className="min-w-0 flex-1">
        {state === "saved" ? (
          <p className="text-ink">Saved to your memory. You can delete it any time on the Memory page.</p>
        ) : (
          <>
            <label htmlFor="memory-text" className="font-semibold text-ink">
              Save this to your memory?
            </label>
            <p className="text-ink-2">Only you will see it. Edit it first if you like.</p>
            <textarea id="memory-text" value={text} maxLength={500} onChange={(e) => setText(e.target.value)} rows={2} className={`${inputClass} mt-2`} />
            <div className="mt-2 flex gap-2">
              <Button size="sm" disabled={state === "busy" || !text.trim()} onClick={save}>
                Save memory
              </Button>
              <Button size="sm" variant="secondary" onClick={() => setState("dismissed")}>
                Dismiss
              </Button>
            </div>
          </>
        )}
        {error && (
          <p role="alert" className="mt-2 text-strike">
            {error}
          </p>
        )}
      </div>
    </div>
  );
}
