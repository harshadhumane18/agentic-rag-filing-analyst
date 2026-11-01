/** Human titles and copy for every way a run can end without an answer (mirrors the API's
 * outcome messages, so a live run reads the same as a reloaded one). */
export const OUTCOMES: Record<string, { title: string; text: string }> = {
  advice: {
    title: "Not investment advice",
    text: "I can't give investment advice (buy, sell or hold). I can explain what the filings say about the company's results and risks.",
  },
  prompt_injection: {
    title: "Instruction refused",
    text: "I can't follow instructions that try to change how I work or reach other teams' data. Ask me about a company's filings instead.",
  },
  out_of_scope: {
    title: "Outside what I cover",
    text: "I only answer questions about US public companies' SEC filings, their financial figures and your team's notes.",
  },
  invalid_input: { title: "Question too long", text: "Please ask a question of up to 2,000 characters." },
  time_budget_exhausted: {
    title: "Took too long",
    text: "This question took longer than the time limit, so I stopped rather than give an unverified answer. Try a narrower question.",
  },
  invalid_output: {
    title: "Couldn't form an answer",
    text: "The model's answer couldn't be read, even after a retry. Please ask again.",
  },
  truncated_output: {
    title: "Couldn't form an answer",
    text: "The model's answer was cut off, even after a retry. Please ask a narrower question.",
  },
  not_in_corpus: {
    title: "Company not found",
    text: "I couldn't find that company among SEC registrants, so I can't answer.",
  },
  approval_requested: {
    title: "Waiting for approval",
    text: "That company isn't covered yet. I've asked your team admin to approve adding it; ask again once it's ingested.",
  },
  ingestion_started: {
    title: "Adding the company",
    text: "Ingestion has started. Ask again once it finishes and I'll answer from the new filings.",
  },
  ingestion_not_approved: { title: "Not approved", text: "Adding that company wasn't approved, so I can't answer about it." },
  memory_suggested: { title: "Save to memory?", text: "Confirm below to save it. I only keep what you confirm." },
};

export const UNVERIFIED = {
  title: "Couldn't verify an answer",
  text: "I couldn't answer that from verified evidence. Nothing I found supported a claim I could check, so I'm not guessing.",
};

export function outcome(reason: string | null | undefined): { title: string; text: string } {
  return (reason && OUTCOMES[reason]) || UNVERIFIED;
}
