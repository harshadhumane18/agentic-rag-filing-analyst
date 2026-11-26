"""Tiered, resumable evaluation runs.

retrieval  retrieval metrics only (no LLM)        smoke  the fixed smoke subset, end to end
full       every question, judges + calibration

A run pins one (provider, model) per role at start; every question's result is checkpointed;
a pinned model becoming unavailable (free-tier quota) stops the run cleanly and the next
invocation with the same run id resumes it with the same pins and config hash.
"""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.auth.principal import Principal, Role
from filing_analyst.db.tenant import tenant_session
from filing_analyst.evals.fingerprint import corpus_fingerprint
from filing_analyst.evals.golden import Question
from filing_analyst.evals.judges import (
    JudgeVerdict,
    calibrate,
    in_secondary_sample,
    judge_answer,
    needs_judge,
)
from filing_analyst.evals.locate import gold_groups
from filing_analyst.evals.metrics import (
    Estimate,
    Judgement,
    Scores,
    aggregate,
    bootstrap_mean,
    evidence_recall_at_k,
    hit_at_k,
    mrr,
    score_question,
    wilson,
)
from filing_analyst.evals.pipeline import AnswerPipeline
from filing_analyst.llm.config import LlmConfig, RouteConfig
from filing_analyst.llm.errors import NoAllowedProviderError, PinnedRouteUnavailableError
from filing_analyst.llm.protocols import ChatClient

SM = async_sessionmaker[AsyncSession]
ROLES = ("reasoning", "judge", "judge_secondary")
EVAL_USER = UUID(int=0)  # eval principals act as a team, not as a real user


@dataclass
class RunDeps:
    sm_worker: SM
    sm_app: SM
    judge_client: ChatClient
    pins: dict[str, RouteConfig]
    golden_version: str
    golden_hash: str
    models: dict[str, str] = field(default_factory=dict)  # embedding/NLI ids, for the fingerprint
    _principals: dict[str, Principal] = field(default_factory=dict)

    async def principal_for(self, team: str) -> Principal:
        if team not in self._principals:
            async with tenant_session(self.sm_worker, tenant_id=None, user_id=None) as s:
                tid = (
                    await s.execute(text("select auth.tenant_by_slug(:s)"), {"s": team})
                ).scalar()
            if tid is None:
                raise ValueError(f"unknown team {team!r} (run the demo seed)")
            self._principals[team] = Principal(EVAL_USER, UUID(str(tid)), Role.ANALYST, "api_key")
        return self._principals[team]


def resolve_pins(cfg: LlmConfig, available: set[str]) -> dict[str, RouteConfig]:
    """First available route per role, preferring providers allowed to see private data so one
    pinned model can serve team-note questions too."""
    pins = {}
    for role in ROLES:
        routes = [r for r in cfg.roles.get(role, []) if r.provider in available]
        private_ok = [r for r in routes if cfg.providers[r.provider].allows_private]
        if routes:
            pins[role] = (private_ok or routes)[0]
    return pins


def _pins_json(pins: dict[str, RouteConfig]) -> dict[str, dict[str, str]]:
    return {role: {"provider": r.provider, "model": r.model} for role, r in sorted(pins.items())}


def config_hash(
    pipeline_config: dict[str, Any],
    golden_hash: str,
    pins: dict[str, RouteConfig],
    tier: str,
    corpus: str,
) -> str:
    """Everything a result depends on; corpus = evals.fingerprint.corpus_fingerprint."""
    canonical = json.dumps(
        {
            "pipeline": pipeline_config,
            "golden": golden_hash,
            "pins": _pins_json(pins),
            "tier": tier,
            "corpus": corpus,
        },
        sort_keys=True,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def _verdict_json(v: JudgeVerdict | None) -> dict[str, Any] | None:
    if v is None:
        return None
    return {
        "correct": v.correct,
        "faithful": v.faithful,
        "unsupported_claims": sorted(v.unsupported_claims),
        "rationale": v.rationale,
        "key_points": list(v.key_points) if v.key_points is not None else None,
    }


def _verdict(d: dict[str, Any] | None) -> JudgeVerdict | None:
    if not d:
        return None
    points = d.get("key_points")
    return JudgeVerdict(
        d["correct"],
        d["faithful"],
        frozenset(d["unsupported_claims"]),
        d["rationale"],
        tuple(points) if points is not None else None,
    )


UPSERT_RESULT = text(
    "insert into eval_results (run_id, question_id, status, output, scores, judge, latency_ms, "
    "tokens) values (:r, :q, :st, cast(:o as jsonb), cast(:sc as jsonb), cast(:j as jsonb), "
    ":l, :t) "
    "on conflict (run_id, question_id) do update set status = excluded.status, "
    "output = excluded.output, scores = excluded.scores, judge = excluded.judge, "
    "latency_ms = excluded.latency_ms, tokens = excluded.tokens, created_at = now()"
)


async def _start(
    deps: RunDeps,
    tier: str,
    pipeline: AnswerPipeline,
    h: str,
    run_id: UUID | None,
    corpus: str,
) -> tuple[UUID, dict[str, RouteConfig]]:
    async with tenant_session(deps.sm_worker, tenant_id=None, user_id=None) as s:
        if run_id is not None:
            row = (
                await s.execute(
                    text("select config_hash, pins from eval_runs where id = :r"), {"r": run_id}
                )
            ).one()
            pins = {role: RouteConfig(**p) for role, p in row.pins.items()}
            if row.config_hash != config_hash(
                pipeline.config(), deps.golden_hash, pins, tier, corpus
            ):
                raise ValueError(
                    "pipeline config, golden set or corpus changed since this run started; "
                    "start a new run"
                )
            return run_id, pins
        new_id = (
            await s.execute(
                text(
                    "insert into eval_runs (tier, pipeline, config_hash, config, golden_version, "
                    "golden_hash, pins, status) values (:t, :p, :h, cast(:c as jsonb), :gv, :gh, "
                    "cast(:pins as jsonb), 'running') returning id"
                ),
                {
                    "t": tier,
                    "p": pipeline.name,
                    "h": h,
                    "c": json.dumps(pipeline.config()),
                    "gv": deps.golden_version,
                    "gh": deps.golden_hash,
                    "pins": json.dumps(_pins_json(deps.pins)),
                },
            )
        ).scalar_one()
    return UUID(str(new_id)), deps.pins


async def run_eval(
    tier: str,
    pipeline: AnswerPipeline,
    *,
    questions: list[Question],
    deps: RunDeps,
    run_id: UUID | None = None,
    max_questions: int | None = None,
    judge: bool = True,
) -> UUID:
    strategy = str(pipeline.config().get("strategy", "section_tables"))
    corpus = await corpus_fingerprint(deps.sm_worker, strategy, deps.models)
    h = config_hash(pipeline.config(), deps.golden_hash, deps.pins, tier, corpus)
    run_id, pins = await _start(deps, tier, pipeline, h, run_id, corpus)
    if "reasoning" in pins:
        pipeline.chat_kwargs["pin"] = pins["reasoning"]
    async with tenant_session(deps.sm_worker, tenant_id=None, user_id=None) as s:
        done = set(
            (
                await s.execute(
                    text(
                        "select question_id from eval_results where run_id = :r "
                        "and status = 'scored'"
                    ),
                    {"r": run_id},
                )
            ).scalars()
        )
    async with tenant_session(deps.sm_worker, tenant_id=None, user_id=None) as s:
        names = {
            str(r.ticker): str(r.name)
            for r in (await s.execute(text("select ticker, name from companies"))).all()
        }
    todo = [q for q in questions[:max_questions] if q.id not in done]

    for q in todo:
        principal = await deps.principal_for(q.ask_as_team) if q.ask_as_team else None
        gold = await gold_groups(
            deps.sm_worker, q, strategy, principal.tenant_id if principal else None
        )
        status = "scored"
        output: dict[str, Any] = {}
        scores: dict[str, Any] = {}
        judged: dict[str, Any] | None = None
        latency: int | None = None
        tokens: int | None = None
        try:
            if tier == "retrieval":
                ids = [c.ref.chunk_id for c in await pipeline.retrieve(q, principal)]
                output = {"retrieved": [str(i) for i in ids]}
                scores = {
                    "hit_at_5": hit_at_k(ids, gold, 5),
                    "hit_at_10": hit_at_k(ids, gold, 10),
                    "mrr": mrr(ids, gold),
                    "recall_at_10": evidence_recall_at_k(ids, gold, 10),
                    "gold_n": sum(len(g) for g in gold.values()),
                    "gold_incomplete": any(not g for g in gold.values()),
                }
            else:
                out = await pipeline.answer(q, principal)
                ids = [c.ref.chunk_id for c in out.retrieved]
                primary = secondary = None
                needs = judge and needs_judge(q, tier)
                if needs:
                    primary = await judge_answer(
                        deps.judge_client, q, out, role="judge", chat_kwargs={"pin": pins["judge"]}
                    )
                    if tier == "full" and in_secondary_sample(q.id) and "judge_secondary" in pins:
                        secondary = await judge_answer(
                            deps.judge_client,
                            q,
                            out,
                            role="judge_secondary",
                            chat_kwargs={"pin": pins["judge_secondary"]},
                        )
                sc = score_question(
                    q,
                    out.answer,
                    ids,
                    gold,
                    primary.judgement() if primary else Judgement(None, None, None),
                    names=names,
                )
                output = {
                    "answer": out.answer.model_dump(mode="json"),
                    "retrieved": [str(i) for i in ids],
                    "cache_hits": out.cache_hits,
                    "cost_usd": None if out.cost_usd is None else str(out.cost_usd),
                    "trajectory": out.trajectory,
                }
                scores, latency, tokens = asdict(sc), out.latency_ms, out.tokens
                judged = {"primary": _verdict_json(primary), "secondary": _verdict_json(secondary)}
        except PinnedRouteUnavailableError as exc:
            if not exc.outage:
                status, output = "error", {"error": str(exc)}
                await _save(deps, run_id, q.id, status, output, {}, None, None, None)
                continue
            await _save(
                deps,
                run_id,
                q.id,
                "provider_unavailable",
                {"error": str(exc)},
                {},
                None,
                None,
                None,
            )
            return run_id  # stop cleanly; resume later with the same run id and pins
        except NoAllowedProviderError as exc:
            await _save(
                deps,
                run_id,
                q.id,
                "provider_unavailable",
                {"error": str(exc)},
                {},
                None,
                None,
                None,
            )
            return run_id  # stop cleanly; resume later with the same run id and pins
        except ValueError as exc:
            status, output = "error", {"error": str(exc)}
        await _save(deps, run_id, q.id, status, output, scores, judged, latency, tokens)

    await _finish(deps, run_id, tier, [q for q in questions[:max_questions]])
    return run_id


async def _save(
    deps: RunDeps,
    run_id: UUID,
    qid: str,
    status: str,
    output: dict[str, Any],
    scores: dict[str, Any],
    judged: dict[str, Any] | None,
    latency: int | None,
    tokens: int | None,
) -> None:
    async with tenant_session(deps.sm_worker, tenant_id=None, user_id=None) as s:
        await s.execute(
            UPSERT_RESULT,
            {
                "r": run_id,
                "q": qid,
                "st": status,
                "o": json.dumps(output),
                "sc": json.dumps(scores),
                "j": json.dumps(judged) if judged else None,
                "l": latency,
                "t": tokens,
            },
        )


def _retrieval_summary(
    rows: dict[str, dict[str, Any]], questions: list[Question]
) -> dict[str, Any]:
    def summarise(ids: list[str]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for metric, key in (("hit@5", "hit_at_5"), ("hit@10", "hit_at_10")):
            vals = [rows[i][key] for i in ids if rows[i].get(key) is not None]
            if vals:
                lo, hi = wilson(int(sum(vals)), len(vals))
                out[metric] = asdict(Estimate(sum(vals) / len(vals), lo, hi, len(vals)))
        for metric, key in (("mrr", "mrr"), ("evidence_recall@10", "recall_at_10")):
            m = [rows[i][key] for i in ids if rows[i].get(key) is not None]
            if m:
                lo, hi = bootstrap_mean(m)
                out[metric] = asdict(Estimate(sum(m) / len(m), lo, hi, len(m)))
        return out

    ids = [q.id for q in questions if q.id in rows]
    types = sorted({q.type for q in questions if q.id in rows})
    return {
        "overall": summarise(ids),
        "by_type": {
            t: summarise([q.id for q in questions if q.type == t and q.id in rows]) for t in types
        },
    }


def run_summary(
    rows: Sequence[Any], tier: str, questions: list[Question], prompt: str | None
) -> dict[str, Any] | None:
    """A finished run's summary from its rows; None while a question is missing or unavailable."""
    by_id = {r.question_id: r for r in rows}
    if any(q.id not in by_id or by_id[q.id].status == "provider_unavailable" for q in questions):
        return None
    scored = {r.question_id: r for r in rows if r.status == "scored"}
    if tier == "retrieval":
        summary = _retrieval_summary({k: v.scores for k, v in scored.items()}, questions)
        summary["gold_incomplete"] = sorted(
            k for k, v in scored.items() if v.scores.get("gold_incomplete")
        )
    else:
        scores = {k: Scores(**v.scores) for k, v in scored.items()}
        errors = sorted(r.question_id for r in rows if r.status == "error")
        summary = asdict(aggregate(scores, questions, errors))
        primary = {
            k: v
            for k, v in ((k, _verdict((r.judge or {}).get("primary"))) for k, r in scored.items())
            if v is not None
        }
        secondary = {
            k: v
            for k, v in ((k, _verdict((r.judge or {}).get("secondary"))) for k, r in scored.items())
            if v is not None
        }
        truth = {k: s.numeric_correct for k, s in scores.items() if s.numeric_correct is not None}
        if primary:
            summary["calibration"] = asdict(calibrate(primary, truth, secondary))
        summary["errors"] = errors
        summary["gold_incomplete"] = sorted(k for k, sc in scores.items() if sc.gold_incomplete)
    if prompt:
        summary["prompt"] = prompt  # the gate compares it with the baseline's
    return summary


async def _finish(deps: RunDeps, run_id: UUID, tier: str, questions: list[Question]) -> None:
    async with tenant_session(deps.sm_worker, tenant_id=None, user_id=None) as s:
        prompt = await s.scalar(
            text("select config->>'prompt' from eval_runs where id = :r"), {"r": run_id}
        )
        rows = (
            await s.execute(
                text(
                    "select question_id, status, scores, judge from eval_results where run_id = :r"
                ),
                {"r": run_id},
            )
        ).all()
    summary = run_summary(rows, tier, questions, prompt)
    if summary is None:
        return
    async with tenant_session(deps.sm_worker, tenant_id=None, user_id=None) as s:
        await s.execute(
            text(
                "update eval_runs set status = 'done', finished_at = now(), "
                "summary = cast(:s as jsonb) where id = :r"
            ),
            {"s": json.dumps(summary), "r": run_id},
        )
