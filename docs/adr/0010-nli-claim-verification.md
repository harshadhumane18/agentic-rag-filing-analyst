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
3. **Textual claims:** a local NLI cross-encoder must judge that a cited passage entails the claim (probability ≥ the calibrated threshold, 0.6 since M9) and that entailment outweighs contradiction.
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

## Calibration (2026-10-28, M9)

The 0.5 threshold was a default, not a measurement. M9 calibrates it on a constructed set (`evals/nli/v1.jsonl`, `make eval-nli`; report in [nli-calibration.md](../reports/eval/nli-calibration.md)).

**How the set is built.** **Labels are by construction, not human-annotated.** 109 filing passages were sampled from Items 1, 1A and 7. For each, the local model restates one statement of the passage in its own words:
- **pos:** the restatement against its own passage (entailed).
- **b:** the restatement with its direction or one figure changed, against its own passage (not entailed).
- **a:** the restatement against the same section of another company's filing (not entailed).
- **c:** the restatement against another section of the same filing (not entailed).

That gives 353 pairs. Each pair is scored exactly as the verifier scores a citation: the best 2-sentence window, and entailment must outweigh contradiction. The threshold is chosen on a dev split (70% of passages) as the lowest with precision ≥ 0.9 on "supported", and reported on the held-out 30%.

**Result.**

| Split | Precision (supported) | Recall | Pairs |
|---|---|---|---|
| Dev | 0.90 [0.82, 0.95] | 0.99 | 250 |
| Test (held out) | 1.00 [0.90, 1.00] | 1.00 | 103 |

The chosen value was 0.627. Every threshold from 0.50 to 0.627 classifies this set identically, so the setting is **0.6** (`FA_NLI_THRESHOLD`).

**What it shows, and what it doesn't.**
- **The model separates supported from unrelated passages well:**
  - (a), another company's same section: 2 of 109 accepted
  - (c), another section of the same filing: 0 of 109 accepted
- **It does not separate a claim from the same claim with a flipped direction or a changed figure:**
  - (b): 6 of 26 accepted
  - This is why numeric claims never rely on NLI. They go through the deterministic metric/period/unit/direction checks, with a masked-number contradiction check on top (M9).
- **The positives are restatements of a single window, so they are easier than real agent claims.** That makes the recall optimistic. Precision is the number that matters for the "never show an unsupported claim" goal.
- **The labels have not been checked by a human.**
