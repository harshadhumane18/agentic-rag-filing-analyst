/** Mirrors the backend contracts (answers/schema.py, agent/events.py). */

export type ChunkRef = {
  kind: "chunk";
  chunk_id: string;
  document_id: string;
  char_start: number;
  char_end: number;
  source_kind: "filing" | "team_note";
};
export type FactRef = {
  kind: "fact";
  fact_id: string;
  concept: string;
  company_cik: string;
  period_end: string;
  value: string;
  unit: string;
  filing_accession: string;
};
export type CalcRef = { kind: "calc"; expr: string; inputs: Record<string, string>; result: string };
export type EvidenceRef = ChunkRef | FactRef | CalcRef;

export type Claim = {
  text: string;
  kind: "numeric" | "textual";
  citations: EvidenceRef[];
  verified: boolean;
  unverified_note: string | null;
};

export type Answer = {
  answer_markdown: string;
  claims: Claim[];
  confidence: number;
  abstained: boolean;
  partial?: boolean; // a computation was asked for but only its inputs were verified
  abstain_reason: string | null;
  as_of: "as_reported" | "latest" | null;
};

type Base = { run_id: string; seq: number; ts: string };
export type AgentEvent =
  | (Base & { type: "run_started"; question: string })
  | (Base & { type: "guard"; passed: boolean; reason: string | null })
  | (Base & { type: "memory_suggested"; content: string })
  | (Base & { type: "context"; standalone: string; memories: number })
  | (Base & { type: "plan"; steps: string[] })
  | (Base & { type: "tool_call"; name: string; args: Record<string, unknown> })
  | (Base & { type: "tool_result"; name: string; ok: boolean; summary: string; evidence_ids: string[] })
  | (Base & { type: "verify"; verified: number; removed: string[]; unverified_notes: string[] })
  | (Base & { type: "claim"; index: number; text: string; claim_kind: "numeric" | "textual" })
  | (Base & {
      type: "approval_required";
      approval_id: string;
      tool: string;
      args: Record<string, unknown>;
      inline: boolean;
    })
  | (Base & { type: "answer"; answer: Answer })
  | (Base & { type: "abstain"; reason: string })
  | (Base & { type: "error"; code: string; message: string })
  | (Base & { type: "run_finished"; status: string; steps: number; tokens: number });

export type Me = {
  user_id: string;
  email: string;
  team: { id: string; slug: string };
  role: "admin" | "analyst";
  via: "session" | "api_key";
};

export type Conversation = { id: string; title: string; created_at: string; updated_at: string };
export type Message = { id: string; role: "user" | "assistant"; content: string; run_id: string | null; created_at: string };

export type Memory = { id: string; content: string; created_at: string };
