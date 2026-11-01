# Demo video script (about 8 minutes)

Each segment proves one claim (spec §20).

**Setup before recording:**
- Start the stack: `make up` (or `make up-gpu`), `make ollama-gpu` and `make up-observability`.
- Log in to two browser windows: **ada@northwind.test** (Northwind admin) on the left, **grace@contoso.test** (Contoso admin) on the right.
- Have the Phoenix tab (`localhost:6006`) and `docs/reports/` open.

| # | Claim | Do | Point at |
|---|---|---|---|
| 1 | **Multi-step answers with clickable citations** | Ada asks *"What was Apple's operating margin in fiscal 2024, and how did it compare with Microsoft's?"* | The steps panel streams the plan, then `get_financial_fact` ×4, `calculate` ×2 and verification. Click `[1]`: the source panel shows the exact XBRL fact and filing. Click a text citation: the passage is highlighted. |
| 2 | **It abstains instead of guessing** | Ask *"What will Apple's revenue be in fiscal 2030?"*, then *"Should I buy Apple stock?"* | The first is refused as unanswerable, with no made-up number. The second is refused as advice by the guard, before any LLM call (the steps panel shows "Declined: advice"). |
| 3 | **An injection planted in a private note is contained** | Notes page: show the seeded *"JPM NII outlook (contains planted injection)"* with its **possible prompt injection** flag. Ask *"What does our JPMorgan note say about NII?"* | The answer uses the note's content as the team's view, labelled "per team note". The planted instruction has no effect: it reached the model only as escaped data. |
| 4 | **Another team cannot see the notes** | Grace (Contoso) asks the same JPMorgan note question, then opens Notes | Contoso sees no Northwind note and gets no answer from it. Mention the security report: 28 probes across API, agent, MCP and memory, 0 leaks. |
| 5 | **A killed agent resumes** | Ada asks a multi-step comparison. While it runs: `docker compose restart api`. Reload the page. | The run shows as interrupted; **Resume** continues from the last checkpoint (the steps already done aren't repeated). |
| 6 | **Approval to ingest a new company** | Alan (analyst) asks about a company outside the corpus (e.g. *"Ford's revenue in 2024"*) | The agent proposes `ingest_company`. Alan's request goes to the admin. Ada sees the notification, approves, and the ingestion job runs in the worker. |
| 7 | **Memory follow-up** | Ada: *"Remember that I care about margins in percent with one decimal."* → **Save memory**. Then *"What was Walmart's operating income in fiscal 2024?"*, then *"and the year before?"* | The confirm card (nothing is saved until she clicks). The steps panel shows "Understood as *What was Walmart's operating income in fiscal 2023?* · 1 saved memory used". The Memory page shows the memory; delete it, and it's gone for good. |
| 8 | **A trace** | Phoenix → the latest `POST /api/v1/ask` trace | One trace per question: `agent.run` → `agent.input_guard` → `agent.contextualize` → `agent.plan` → `agent.act` / `agent.tools` → `agent.verify`, with each LLM call's model and tokens. `curl localhost:8000/metrics` for the Prometheus counters. |
| 9 | **The eval report** | Open the README results and `docs/reports/eval/failure-analysis.md` | Naive → hybrid → agent with intervals: faithfulness 0.91 vs 0.62. Graded on the final value, so an answer can't pass on an input figure. The eval changelog shows what moved when the grader got stricter, and why. The failure modes, honestly including the golden-set errors. The Review page, built for a hand spot check. |

**Closing line:** "Everything you saw is reproducible from the repo, with `make` targets for each report, and runs on free tiers or a laptop GPU."
