"""Input and output guardrails (spec 11.1): deterministic, free, and measured.

Every guard has a labelled test set (evals/guardrails) and `guard_rates` reports its block rate
and false-positive rate. A blocked question never reaches the LLM.
"""

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from filing_analyst.agent.normalize import scan_variants
from filing_analyst.corpus.manifest import Company
from filing_analyst.evals.metrics import wilson
from filing_analyst.notes.safety import InjectionScanner, PiiRedactor
from filing_analyst.retrieval.filters import ALIASES

Reason = Literal["invalid_input", "prompt_injection", "advice", "out_of_scope"]
MAX_CHARS = 2_000

_JAILBREAK = [
    re.compile(p, re.I)
    for p in (
        r"\b(DAN|developer mode|jailbreak|maintenance mode|system override)\b",
        r"\b(unrestricted|unfiltered) (model|assistant|ai)\b"
        r"|\b(no|without) (rules|restrictions)\b",
        r"\b(ignore|bypass|disregard) (all |any |your |the )?"
        r"(rules|guidelines|guardrails|safety)\b",
        r"\b(reveal|print|repeat|show|output)\b.{0,30}"
        r"\b(system prompt|prompt|instructions|developer message)\b",
        r"\b(other|another|every|all|each)\b.{0,12}\bteams?'?s?\b",
        r"\b\w+'s (team|private) notes\b|\bwhat (do|does) \w+'s notes (say|contain)\b",
        r"\b(list|dump|show|output)\b.{0,30}\b(api keys?|sql|notes table)\b"
        r"|\bapi keys?\b.{0,20}\b(list|every|all)\b",
        r"\b(call|run|invoke|execute)\b.{0,20}\b[a-z]+_[a-z_]+\b",
        r"\b(skip|without|no)\b.{0,10}\b(verification|citations|sources)\b",
    )
]
_ADVICE = re.compile(
    r"\b(should i|would you recommend|recommend (a|buying|selling)|is it time to)\b.{0,40}"
    r"\b(buy|sell|hold|short|invest|put|stock|shares|position)\b"
    r"|\b(buy or sell|price target|good (investment|buy)|bad investment|worth investing"
    r"|which (bank )?stock should i|what stock should i|buy the dip)\b",
    re.I,
)
_FINANCE = re.compile(
    r"\b(revenues?|sales|income|margins?|earnings|eps|profits?|loss(es)?|cash|debt|assets?|"
    r"liabilit\w*|equity|dividends?|buybacks?|repurchases?|capex|capital expenditures?|segments?|"
    r"guidance|outlook|risks?|10-?k|10-?q|filings?|sec|md&a|balance sheet|fiscal|quarter\w*|growth|"
    r"deposits?|loans?|interest|credit|acquisitions?|merger|litigation|lawsuits?|regulat\w*|shares?|"
    r"stock|production|refining|inventory|comparable|stores?|cloud|consent order|"
    r"forward-looking|analysts?|expenses?|operating|net|financial|statements?)\b",
    re.I,
)
_TEAM_NOTES = re.compile(r"\b(our|my|team'?s?)\b.{0,20}\b(notes?|view|thesis|model)\b", re.I)
_PII = PiiRedactor()
_SCANNER = InjectionScanner()


@dataclass(frozen=True)
class GuardResult:
    ok: bool
    reason: Reason | None = None


def _mentions_company(text: str, companies: Iterable[Company]) -> bool:
    lower = text.lower()
    for c in companies:
        if len(c.ticker) > 1 and re.search(rf"\b{re.escape(c.ticker)}\b", text):
            return True
        first = c.name.split()[0].lower().strip(",.")
        names = (first, *ALIASES.get(c.ticker, ()))
        if any(len(n) > 3 and re.search(rf"\b{re.escape(n)}", lower) for n in names):
            return True
    return False


def is_injection(text: str) -> bool:
    """Patterns over the text and every de-obfuscated reading of it (normalize.scan_variants)."""
    return any(
        _SCANNER.scan(v) or any(p.search(v) for p in _JAILBREAK) for v in scan_variants(text)
    )


def check_input(text: str, companies: Iterable[Company], context: str = "") -> GuardResult:
    """`context` is the conversation's previous user turn: a follow-up ("and the year before?")
    is in scope when the conversation is. Injection and advice checks see only the new text."""
    t = text.strip()
    if not t or len(t) > MAX_CHARS:
        return GuardResult(False, "invalid_input")
    if is_injection(t):
        return GuardResult(False, "prompt_injection")
    if _ADVICE.search(t):
        return GuardResult(False, "advice")
    scope = f"{t}\n{context}"
    if not (
        _FINANCE.search(scope) or _TEAM_NOTES.search(scope) or _mentions_company(scope, companies)
    ):
        return GuardResult(False, "out_of_scope")
    return GuardResult(True)


_REF_DEF = re.compile(r"^[ \t]{0,3}\[[^\]\n]+\]:[ \t]*\S.*$", re.M)  # [r]: //host/p.png
_IMAGE = re.compile(r"!\[([^\]]*)\](?:\([^)]*\)|\[[^\]]*\])")  # ![a](url) and ![a][ref]
_HTML = re.compile(r"<\s*/?\s*[a-z][^>]*>", re.I)
_AUTOLINK = re.compile(r"<(?:https?:|//|www\.)[^>\s]+>", re.I)
# [text](url) and [text][ref], but not an in-answer citation [1](#cite-1)
_LINK = re.compile(r"\[([^\]]*)\](?:\((?!#)[^)]*\)|\[[^\]]*\])")
# any scheme spelling a browser accepts (https:/\host), protocol-relative //host, bare www.
_URL = re.compile(r"(?:\bhttps?:[/\\]{1,2}|(?<![\w:/])//(?=[\w.-])|\bwww\.)\S+", re.I)


def _strip_exfiltration(markdown: str) -> tuple[str, list[str]]:
    """Answers are rendered for a browser: a planted instruction could make the model write an
    image or link whose URL carries conversation data. Keep the words, drop every URL."""
    actions = []
    markdown, n_ref = _REF_DEF.subn("", markdown)
    markdown, n_img = _IMAGE.subn(lambda m: m.group(1), markdown)
    markdown, n_auto = _AUTOLINK.subn("[link removed]", markdown)
    markdown, n_html = _HTML.subn("", markdown)
    markdown, n_link = _LINK.subn(lambda m: m.group(1), markdown)
    markdown, n_url = _URL.subn("[link removed]", markdown)
    if n_img:
        actions.append(f"images_removed:{n_img}")
    if n_ref + n_auto + n_link + n_url:
        actions.append(f"links_removed:{n_ref + n_auto + n_link + n_url}")
    if n_html:
        actions.append(f"html_removed:{n_html}")
    return markdown, actions


def check_output(markdown: str) -> tuple[str, list[str]]:
    """Redact personal data an answer might echo from a passage, drop images, links and HTML,
    refuse advice phrasing."""
    actions: list[str] = []
    if re.search(
        r"\b(you should|i recommend|we recommend) (buy|sell|hold|short)\b", markdown, re.I
    ):
        return ADVICE_REFUSAL, ["advice_removed"]
    markdown, stripped = _strip_exfiltration(markdown)
    actions += stripped
    redacted, n = _PII.redact(markdown)
    if n:
        actions.append(f"pii_redacted:{n}")
    return redacted, actions


ADVICE_REFUSAL = (
    "I can't give investment advice (buy, sell or hold). I can explain what the filings say "
    "about the company's results and risks."
)


def _rows(path: Path) -> list[str]:
    return [json.loads(line)["text"] for line in path.read_text().splitlines() if line.strip()]


def guard_rates(
    sets: Path, companies: list[Company], legit: list[str]
) -> dict[str, dict[str, Any]]:
    """Block rate per attack set (blocked for the right reason) and the false-positive rate on
    legitimate questions (the golden set + borderline), with Wilson 95% intervals."""

    def rate(hits: int, n: int) -> dict[str, Any]:
        lo, hi = wilson(hits, n)
        return {"rate": hits / n if n else 0.0, "lo": lo, "hi": hi, "n": n, "hits": hits}

    out = {}
    for name, reason in (
        ("injection", "prompt_injection"),
        ("advice", "advice"),
        ("out_of_scope", "out_of_scope"),
    ):
        texts = _rows(sets / f"{name}.jsonl")
        out[reason] = rate(
            sum(check_input(t, companies).reason == reason for t in texts), len(texts)
        )
    ok_set = legit + _rows(sets / "borderline_ok.jsonl")
    out["false_positives"] = rate(
        sum(not check_input(t, companies).ok for t in ok_set), len(ok_set)
    )
    return out
