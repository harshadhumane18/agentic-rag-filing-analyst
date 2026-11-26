# Limitations

Moved from the README on 2026-11-26, word for word (links adjusted to this folder). It describes the state before the golden v2 test run;
the later measurements are in [the evaluation reports](reports/eval/). Out of date since the test run: the first point
(see [the test results](reports/eval/2026-11-26-test-final.md)) and "Interactive use is fine" (test-run latency p95 is 90.0 s).

- **The accuracy numbers come from a local 7B model.** Calculations (0.11 correct) and multi-company comparisons (0.12) are weak at that size. The production-model run is pending, quota-bound.
- **The golden set is generated, then frozen.** XBRL templates, LLM-drafted narrative questions filtered by quote checks, and unanswerables. Two of its "future period" questions have since become answerable (see the failure analysis). There is no human-labelled set yet. The Review page is built for an owner spot check of 20 answers, which hasn't been done yet. The NLI calibration labels are by construction, not human ([ADR-0010](adr/0010-nli-claim-verification.md)).
- **The guards are patterns plus a small local classifier.** They still miss more than half of the held-out injection set. The real boundary is RLS plus untrusted-data escaping, not the classifier ([ADR-0014](adr/0014-deterministic-measured-guardrails.md)).
- **The corpus is 32 US companies, FY2022–FY2024** (plus later filings ingested on request). Answers are only as current as the ingested filings, and there is no web search ([ADR-0011](adr/0011-no-web-search.md)).
- **Free-tier rate limits shape everything.** Batch evals pace themselves and can take hours. Interactive use is fine.
- **Deployment is a documented path, not a running cloud deployment.** api and worker don't have a read-only root filesystem yet ([hardening review](hardening.md)).

