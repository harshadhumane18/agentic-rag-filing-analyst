# ADR-0003: OpenAI-compatible LLM client with data-class routing and fallback

**Status:** Accepted (2026-10-26)

## Context
- **$0 budget:** every LLM comes from a free tier (Groq, Gemini, OpenRouter `:free`) or a local Ollama model. Free tiers rate-limit hard and change often.
- **Project 2 integration:** a future gateway will sit in front of the providers, so switching to it must be a configuration change.
- **Privacy:** some free tiers may use prompts to improve their products, or log them. Teams' private notes, conversations, memories and questions must never reach those providers.

## Decision
1. **One client, one wire format.** Every call goes through `LlmClient`, which speaks the **OpenAI Chat Completions** format to each provider's OpenAI-compatible endpoint.
   - Model ids live only in `config/llm.yaml`.
   - **Project 2 hook:** point a provider's `base_url` at the gateway.
2. **Data classification:**
   - `PUBLIC` means only SEC content plus our prompts (evals, golden-set generation).
   - `PRIVATE` means anything user-originated.
   - **Rule:** `PRIVATE` requests may only use providers with `allows_private: true`, which today are **Groq and local Ollama**. They never go to Gemini's free tier or OpenRouter `:free`.
   - If no allowed provider is available, the request fails with an error. It is **never** silently rerouted. Enforced by `resolve_routes` and covered by tests.
3. **Error classes drive behaviour:**

   | Error class | Behaviour |
   |---|---|
   | `RATE_LIMITED`, `SERVER`, `TIMEOUT`, `CONNECTION`, `MALFORMED` | Retry the same provider with jittered backoff, up to `max_attempts`, then fall back to the next provider |
   | `AUTH` | Fall back immediately, without retrying |
   | `UNSUPPORTED` (404, 413, or codes such as `tool_use_failed`, `model_decommissioned`, `model_not_found`, `context_length_exceeded`) | This provider or model can't serve the request: fall back immediately, without retrying |
   | `BAD_REQUEST` (any other 4xx) | Raise. It's our bug, and another provider won't fix it |
   | `Retry-After` longer than `FA_LLM_MAX_RETRY_WAIT_S` | Skip straight to the next provider instead of sleeping |

4. **A circuit breaker per provider**: it opens after 5 consecutive failures, cools down for 60s, then allows one trial call.
   - **Limitation:** the breaker is in-process, so each API or worker process learns separately. That's acceptable at this scale and noted for Project 2's gateway.
5. **Cache only `PUBLIC` responses**, keyed on provider, model and the full request. Private requests are never cached.
6. **Failure isolation:**
   - Malformed or unexpected response shapes (including empty answers) become a retryable `MALFORMED` error, never a crash, and are never cached.
   - Cache and accounting outages are logged and ignored.
   - Any unexpected exception or cancellation still releases the breaker's half-open trial.
   - Error details keep only the provider's error **code**, never the body text, because bodies can echo private prompts or model output.
7. **Accounting:** each attempt is recorded in `llm_calls` with tokens, latency and an **as-if-paid** cost from a price table. No prompt or response content is stored there or in trace spans.

## Groq's data handling (checked 2026-10-26)
- **Retention:** Groq's ["Your Data" docs](https://console.groq.com/docs/your-data) say inference inputs and outputs are **not retained by default**, apart from batch, fine-tuning and abuse-investigation cases. **Zero Data Retention** can be enabled in Data Controls.
  - **Owner action:** turn on Zero Data Retention for this project's Groq account.
- **Training:** a "no training on customer data" statement appears in third-party summaries and a community quote of the GroqCloud terms ([community thread](https://community.groq.com/t/data-privacy/402)). We did **not** confirm it in Groq's primary legal documents. The security report must state it this way, and the Services Agreement and DPA should be re-checked before any real deployment.

## Addendum (2026-11-22, freeze phase): the NVIDIA provider
- **Why:** the final evaluation needs a strong answer model at $0. The OpenAI key expired; Groq's
  paid tier, Mistral's free tier and OpenRouter's free tier were not usable; Gemini's free Flash
  tier allows only ~20 requests/day. NVIDIA's free API (build.nvidia.com, "up to 40 rpm") serves
  `nvidia/nemotron-3-ultra-550b-a55b`, which passed a tool-call and a `json_schema` test call.
- **Config:** an `nvidia` provider in `config/llm.yaml`. It is listed **last before ollama** in the
  `reasoning` and `fast` roles, so the app's live fallback order is unchanged; eval runs reach it
  by pin. Price 0 (free trial); a 35 requests/min limit.
- **`allows_private: false`.** The [NVIDIA API Trial Terms of Service](https://assets.ngc.nvidia.com/products/api-catalog/legal/NVIDIA%20API%20Trial%20Terms%20of%20Service.pdf)
  say NVIDIA collects "User Content and Generated Content to improve NVIDIA products and
  services, including AI models", and that users must not include "any confidential
  information". So `PRIVATE` requests never reach NVIDIA. In evals, team-note questions are run
  separately on Groq (`--types team_note`) and reported as their own labelled part.
- **Ollama** is switched off with the provider kill switch during the freeze phase (no local LLM).

## Consequences
- **Positive:** provider outages and rate limits degrade into fallbacks instead of user-visible failures; the privacy rule is mechanical and tested; swapping in the gateway is config-only.
- **Negative:** private traffic has only two allowed providers. When Groq is down and Ollama isn't running, private requests fail ("try again"). That's deliberate.
- **Negative:** fallback models differ in quality. Eval runs pin one model per role (spec §13.4), so results are never mixed.
