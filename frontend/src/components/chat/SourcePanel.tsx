"use client";

import { useQuery } from "@tanstack/react-query";

import { ApiError, api } from "@/lib/api";
import type { EvidenceRef } from "@/lib/types";

type Chunk = {
  id: string;
  document_title: string;
  filing_accession: string | null;
  source_kind: "filing" | "team_note";
  label: string;
  text: string;
  char_start: number;
  char_end: number;
};
type Fact = {
  ticker: string;
  concept: string;
  unit: string;
  value: string;
  period_start: string | null;
  period_end: string;
  fiscal_year: number;
  fiscal_period: string;
  form: string;
  accession: string;
  filed: string;
};

function Highlighted({ chunk, cite: r }: { chunk: Chunk; cite: EvidenceRef & { kind: "chunk" } }) {
  // the citation's span is in document offsets; the chunk starts at chunk.char_start
  const start = Math.max(0, r.char_start - chunk.char_start);
  const end = Math.min(chunk.text.length, r.char_end - chunk.char_start);
  if (start >= end || (start === 0 && end === chunk.text.length)) {
    return <mark className="bg-yellow-100">{chunk.text}</mark>;
  }
  return (
    <>
      {chunk.text.slice(0, start)}
      <mark className="bg-yellow-200">{chunk.text.slice(start, end)}</mark>
      {chunk.text.slice(end)}
    </>
  );
}

function useSource(source: EvidenceRef) {
  const path =
    source.kind === "chunk" ? `/api/v1/sources/chunks/${source.chunk_id}` : source.kind === "fact" ? `/api/v1/sources/facts/${source.fact_id}` : null;
  return useQuery({
    queryKey: ["source", path],
    queryFn: () => api<Chunk | Fact>(path!),
    enabled: !!path,
    retry: false,
  });
}

export function SourcePanel({
  source,
  onClose,
}: {
  source: EvidenceRef;
  onClose: () => void;
  onOpen: (r: EvidenceRef) => void;
}) {
  const q = useSource(source);
  const gone = q.error instanceof ApiError && q.error.status === 404;
  return (
    <section aria-label="Source" className="rounded-lg border border-slate-200 bg-white p-4 text-sm">
      <div className="mb-3 flex items-center justify-between">
        <h2 className="font-semibold">Source</h2>
        <button type="button" onClick={onClose} className="rounded px-2 py-1 text-slate-600 hover:bg-slate-100">
          Back to steps
        </button>
      </div>
      {gone && <p className="text-slate-600">Source no longer available (it may have been deleted).</p>}
      {q.error && !gone && <p role="alert" className="text-red-700">Couldn&apos;t load the source.</p>}
      {q.isLoading && <p className="text-slate-500">Loading…</p>}

      {source.kind === "chunk" && q.data && "text" in q.data && (
        <div>
          <p className="mb-2">
            <span
              className={`rounded px-1.5 py-0.5 text-xs font-medium ${
                q.data.source_kind === "team_note" ? "bg-purple-100 text-purple-800" : "bg-blue-100 text-blue-800"
              }`}
            >
              {q.data.label}
            </span>{" "}
            <span className="text-slate-700">{q.data.document_title}</span>
          </p>
          <p className="whitespace-pre-wrap leading-6">
            <Highlighted chunk={q.data} cite={source} />
          </p>
        </div>
      )}

      {source.kind === "fact" && q.data && "concept" in q.data && (
        <table className="w-full text-left">
          <caption className="mb-2 text-left text-xs text-slate-500">XBRL fact from the company&apos;s own filing</caption>
          <tbody>
            {[
              ["Company", q.data.ticker],
              ["Concept", q.data.concept],
              ["Period", `${q.data.fiscal_period} FY${q.data.fiscal_year} (${q.data.period_start ?? "…"} → ${q.data.period_end})`],
              ["Value", `${Number(q.data.value).toLocaleString("en-US")} ${q.data.unit}`],
              ["Filing", `${q.data.form} ${q.data.accession}, filed ${q.data.filed}`],
            ].map(([k, v]) => (
              <tr key={k} className="border-t border-slate-100">
                <th scope="row" className="py-1 pr-3 font-medium text-slate-600">
                  {k}
                </th>
                <td className="py-1">{v}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {source.kind === "calc" && (
        <div>
          <p className="mb-1 text-xs text-slate-500">Calculated in the sandbox from cited evidence</p>
          <code className="block rounded bg-slate-100 p-2">
            {source.expr} = {Number(source.result).toLocaleString("en-US", { maximumFractionDigits: 4 })}
          </code>
          <p className="mt-2 text-slate-600">
            Inputs: {Object.entries(source.inputs).map(([v, id]) => `${v} ← ${id}`).join(", ")}
          </p>
        </div>
      )}
    </section>
  );
}
