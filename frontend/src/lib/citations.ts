import type { Answer, EvidenceRef } from "@/lib/types";

const key = (r: EvidenceRef) =>
  r.kind === "chunk" ? `chunk:${r.chunk_id}:${r.char_start}` : r.kind === "fact" ? `fact:${r.fact_id}` : `calc:${r.expr}=${r.result}`;

/** Sources numbered by first citation, matching the backend's `[n]` markers. */
export function citationRefs(answer: Answer): EvidenceRef[] {
  const seen = new Map<string, EvidenceRef>();
  for (const claim of answer.claims) {
    for (const ref of claim.citations) {
      if (!seen.has(key(ref))) seen.set(key(ref), ref);
    }
  }
  return [...seen.values()];
}
