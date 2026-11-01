"use client";

import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, Calculator, Database, FileText, NotebookPen } from "lucide-react";

import { Tag } from "@/components/ui";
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
    return <mark className="marker marker-sweep">{chunk.text}</mark>;
  }
  return (
    <>
      <span className="text-ink-3">{chunk.text.slice(0, start)}</span>
      <mark className="marker marker-sweep">{chunk.text.slice(start, end)}</mark>
      <span className="text-ink-3">{chunk.text.slice(end)}</span>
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

const period = (fp: string, fy: number) => (fp === "FY" ? `FY${fy}` : `${fp} FY${fy}`);

function compact(value: number, unit: string): string | null {
  if (unit !== "USD" || Math.abs(value) < 1e6) return null;
  const [d, s] = Math.abs(value) >= 1e9 ? [1e9, "billion"] : [1e6, "million"];
  return `${value < 0 ? "−" : ""}$${(Math.abs(value) / d).toLocaleString("en-US", { maximumFractionDigits: 1 })} ${s}`;
}

/** The evidence behind a citation: the passage with its cited span marked, or the XBRL fact. */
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
  const kindIcon = source.kind === "fact" ? Database : source.kind === "calc" ? Calculator : FileText;
  const KindIcon = kindIcon;
  return (
    <section aria-label="Source" className="ink-in text-sm">
      <div className="mb-4 flex items-center justify-between gap-2">
        <h2 className="flex items-center gap-2 text-[15px] font-bold">
          <KindIcon size={17} strokeWidth={2} aria-hidden="true" className="text-ink-3" />
          Source
        </h2>
        <button type="button" onClick={onClose} className="inline-flex items-center gap-1.5 rounded-md px-2 py-1 text-[13px] font-semibold text-ink-2 hover:bg-desk hover:text-ink">
          <ArrowLeft size={14} strokeWidth={2.2} aria-hidden="true" />
          Back to steps
        </button>
      </div>
      {gone && <p className="text-ink-2">Source no longer available (it may have been deleted).</p>}
      {q.error && !gone && (
        <p role="alert" className="text-strike">
          Couldn&apos;t load the source.
        </p>
      )}
      {q.isLoading && (
        <div aria-hidden="true" className="space-y-2">
          <div className="skeleton-line h-3 w-2/3 rounded" />
          <div className="skeleton-line h-3 w-full rounded" />
          <div className="skeleton-line h-3 w-5/6 rounded" />
        </div>
      )}

      {source.kind === "chunk" && q.data && "text" in q.data && (
        <div>
          <p className="mb-3 flex flex-wrap items-center gap-2">
            {q.data.source_kind === "team_note" ? (
              <Tag tone="note">
                <NotebookPen size={12} strokeWidth={2.2} aria-hidden="true" />
                {q.data.label}
              </Tag>
            ) : (
              <Tag>{q.data.label}</Tag>
            )}
            <span className="font-semibold text-ink-2">{q.data.document_title}</span>
          </p>
          <p className="whitespace-pre-wrap border-l border-rule pl-3 font-serif text-[15px] leading-7 [overflow-wrap:anywhere]">
            <Highlighted chunk={q.data} cite={source} />
          </p>
          {q.data.filing_accession && <p className="mt-3 font-mono text-[11px] text-ink-3">Accession {q.data.filing_accession}</p>}
        </div>
      )}

      {source.kind === "fact" && q.data && "concept" in q.data && (
        <div>
          <p className="text-xs font-semibold text-ink-3">
            {q.data.ticker} · {period(q.data.fiscal_period, q.data.fiscal_year)}
          </p>
          <p className="mt-1 text-[1.75rem] font-bold leading-tight tracking-[-0.02em]">
            <span className="marker marker-sweep">{compact(Number(q.data.value), q.data.unit) ?? Number(q.data.value).toLocaleString("en-US")}</span>
          </p>
          <table className="mt-4 w-full table-fixed text-left text-[13px]">
            <caption className="mb-2 text-left text-xs text-ink-3">XBRL fact from the company&apos;s own filing</caption>
            <tbody>
              {[
                ["Company", q.data.ticker],
                ["Concept", q.data.concept],
                ["Period", `${period(q.data.fiscal_period, q.data.fiscal_year)} (${q.data.period_start ?? "…"} → ${q.data.period_end})`],
                ["Value", `${Number(q.data.value).toLocaleString("en-US")} ${q.data.unit}`],
                ["Filing", `${q.data.form} ${q.data.accession}, filed ${q.data.filed}`],
              ].map(([k, v]) => (
                <tr key={k} className="border-t border-rule">
                  <th scope="row" className="w-24 py-1.5 pr-3 align-top font-semibold text-ink-3">
                    {k}
                  </th>
                  <td className="py-1.5 text-ink [overflow-wrap:anywhere]">{v}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {source.kind === "calc" && (
        <div>
          <p className="mb-2 text-xs font-semibold text-ink-3">Calculated in the sandbox from cited evidence</p>
          <code className="block rounded-md border border-rule bg-desk/50 p-3 font-mono text-[12px] leading-relaxed">
            {source.expr} = <span className="marker">{Number(source.result).toLocaleString("en-US", { maximumFractionDigits: 4 })}</span>
          </code>
          <p className="mt-3 text-ink-2">
            Inputs: {Object.entries(source.inputs).map(([v, id]) => `${v} ← ${id}`).join(", ")}
          </p>
        </div>
      )}
    </section>
  );
}
