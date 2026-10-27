# ADR-0010: Verify every claim before it is shown (numeric checks + local NLI)

**Status:** Accepted (2026-10-27)

## Context
The anti-goal is a confident answer with a wrong number. LLMs paraphrase, round and occasionally invent figures, and they will happily cite a passage that doesn't support the sentence.

## Decision
1. **The answer step drafts claims.** Each claim is one sentence citing evidence ids. Verification then runs before anything reaches the user.
2. **Numeric claims:**
   - **Verified** when every figure matches a cited XBRL fact, a sandboxed calculation, or a number in a cited filing passage (table scales tried), within the eval tolerances (0.5% relative, ±0.1pp).
   - **Kept but flagged "per team note, not verified"** when the figure is supported only by a team note.
   - **Removed** otherwise.
3. **Textual claims:** a local NLI cross-encoder must judge that a cited passage entails the claim (probability ≥ 0.5).
   - **Model:** `Xenova/nli-deberta-v3-xsmall`, quantized ONNX, label order read from its config.
   - **Measured:** supported claim 0.972, contradicted claim 0.000, about 8 ms per pair on CPU.
   - **Why local:** free, fast, and no text leaves the machine.
4. **The final markdown is rendered from surviving claims only,** with numbered sources and "Team note" labels. If nothing survives, the answer abstains.
5. **No token streaming of answer prose.** Streaming raw LLM text would show claims before they're verified. SSE streams every node and tool event live instead, and the answer arrives as one event.
6. **Calculation provenance:**
   - `calculate` only accepts figures that come from this run's evidence: facts, earlier results, or a number that appears in a filing passage.
   - Team-note figures are refused.
   - Literal figures typed into the expression are refused (only small constants and powers of ten are allowed). A trace on the local 7B model caught it typing numbers straight into an expression; that is now blocked.

## Consequences
- **Unsupported claims never reach the user.** In the traced failure on a 7B model, verification removed a wrong "$76.9 billion" and kept only the true figures.
- **Correct but unprovable claims are dropped too.** For example, a percentage worked out in prose without a `calculate` call. The prompts steer the agent to the fetch-then-calculate pattern.
- **NLI can misjudge.** It's a small model with sentence-level entailment, so paraphrases far from the source may be removed. Removing is the safe failure mode.
