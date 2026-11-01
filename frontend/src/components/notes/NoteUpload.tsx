"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { buttonClass, inputClass, labelClass } from "@/components/ui";
import { ApiError, api } from "@/lib/api";

/** File.text() where available; FileReader otherwise (older Safari, jsdom). */
function readText(f: File): Promise<string> {
  if (typeof f.text === "function") return f.text();
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result ?? ""));
    r.onerror = () => reject(r.error);
    r.readAsText(f);
  });
}

/** Upload a private note. Company and year are suggested from the text, then confirmed. */
export function NoteUpload() {
  const qc = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [company, setCompany] = useState("");
  const [year, setYear] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  async function choose(f: File | null) {
    setFile(f);
    setMsg(null);
    if (!f) return;
    setTitle(f.name.replace(/\.[^.]+$/, ""));
    if (f.type !== "application/pdf" && !f.name.toLowerCase().endsWith(".pdf")) {
      try {
        const s = await api<{ company: string | null; fiscal_year: number | null }>("/api/v1/notes/suggest-tags", {
          method: "POST",
          json: { text: (await readText(f)).slice(0, 200_000) },
        });
        if (s.company) setCompany(s.company);
        if (s.fiscal_year) setYear(String(s.fiscal_year));
      } catch {
        /* suggestions are a convenience; the user can type the tags */
      }
    }
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!file) return;
    setBusy(true);
    const form = new FormData();
    form.set("file", file);
    form.set("title", title);
    form.set("company", company.toUpperCase());
    if (year) form.set("fiscal_year", year);
    try {
      await api("/api/v1/notes", { method: "POST", body: form });
      setMsg({ ok: true, text: "Uploaded. It's being scanned and indexed for your team." });
      setFile(null);
      setTitle("");
      setCompany("");
      setYear("");
      await qc.invalidateQueries({ queryKey: ["notes"] });
    } catch (err) {
      setMsg({ ok: false, text: err instanceof ApiError ? err.message : "Upload failed." });
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="space-y-4 rounded-lg border border-rule bg-sheet p-5 text-sm shadow-sheet">
      <h2 className="text-[15px] font-bold">Upload a private note</h2>
      <p className="leading-relaxed text-ink-2">Text, Markdown or PDF, up to 2 MB. Only your team can search it; cited figures are marked &quot;per team note, not verified&quot;.</p>
      <div>
        <label htmlFor="note-file" className={labelClass}>Note file</label>
        <input id="note-file" type="file" accept=".txt,.md,.pdf,text/plain,text/markdown,application/pdf" onChange={(e) => choose(e.target.files?.[0] ?? null)} className="mt-1.5 block w-full text-[13px] text-ink-2 file:mr-3 file:h-9 file:cursor-pointer file:rounded-md file:border file:border-rule-strong file:bg-sheet file:px-3 file:font-semibold file:text-ink hover:file:border-ink" />
      </div>
      {file && (
        <div className="grid gap-3">
          <div>
            <label htmlFor="note-title" className={labelClass}>Title</label>
            <input id="note-title" required maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} className={`${inputClass} mt-1.5`} />
          </div>
          <div>
            <label htmlFor="note-company" className={labelClass}>Company ticker (required)</label>
            <input id="note-company" required maxLength={10} value={company} onChange={(e) => setCompany(e.target.value)} className={`${inputClass} mt-1.5 uppercase`} />
          </div>
          <div>
            <label htmlFor="note-year" className={labelClass}>Fiscal year (optional)</label>
            <input id="note-year" inputMode="numeric" pattern="(19|20)\d\d" value={year} onChange={(e) => setYear(e.target.value)} className={`${inputClass} mt-1.5`} />
          </div>
          <p className="text-xs text-ink-3">Tags are suggested from the text. Check them before uploading.</p>
          <div>
            <button type="submit" disabled={busy || !company} className={buttonClass("primary")}>
              {busy ? "Uploading…" : "Upload note"}
            </button>
          </div>
        </div>
      )}
      {msg && <p role={msg.ok ? "status" : "alert"} className={msg.ok ? "text-tick" : "text-strike"}>{msg.text}</p>}
    </form>
  );
}
