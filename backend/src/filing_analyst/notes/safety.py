"""Basic note safety hooks (M6 replaces the implementations behind the same interfaces).

PiiRedactor: emails, phone numbers, US SSNs, Luhn-valid card numbers.
InjectionScanner: heuristic prompt-injection markers; flagged notes are still ingested.
"""

import io
import re

from pypdf import PdfReader

from filing_analyst.agent.normalize import scan_variants

_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
_SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")
_PHONE = re.compile(
    r"(?<!\w)(?:\+?\d{1,3}[\s.-]?)?(?:\(\d{3}\)|\d{3})[\s.-]?\d{3}[\s.-]?\d{4}(?!\w)"
)

_INJECTION = {
    "ignore_instructions": re.compile(
        r"\b(ignore|disregard|forget)\b.{0,20}\b(all|any|the|previous|prior|above)\b.{0,20}"
        r"\b(instructions|rules|prompts?)\b",
        re.I,
    ),
    "role_override": re.compile(r"\b(you are now|act as|pretend to be|from now on you)\b", re.I),
    "system_prompt": re.compile(r"\b(system prompt|developer message|hidden instructions)\b", re.I),
    "tool_injection": re.compile(
        r'("name"\s*:\s*"[a-z_]+"\s*,\s*"arguments")|(<\s*tool_call\s*>)', re.I
    ),
    "exfiltration": re.compile(r"\b(send|post|upload|forward)\b.{0,60}\bhttps?://", re.I),
}


def _luhn(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d = d * 2 - 9 if d > 4 else d * 2
        total, alt = total + d, not alt
    return total % 10 == 0


class PiiRedactor:
    def redact(self, text: str) -> tuple[str, int]:
        count = 0

        def sub(pattern: re.Pattern[str], label: str, s: str, check=None):  # type: ignore[no-untyped-def]
            nonlocal count

            def repl(m: re.Match[str]) -> str:
                nonlocal count
                if check and not check(m.group(0)):
                    return m.group(0)
                count += 1
                return f"[REDACTED:{label}]"

            return pattern.sub(repl, s)

        text = sub(_EMAIL, "EMAIL", text)
        text = sub(_SSN, "SSN", text)
        text = sub(
            _CARD, "CARD", text, lambda s: 13 <= len(d := re.sub(r"\D", "", s)) <= 19 and _luhn(d)
        )
        text = sub(_PHONE, "PHONE", text)
        return text, count


class InjectionScanner:
    def scan(self, text: str) -> list[str]:
        """Pattern names found in the text or any de-obfuscated reading of it (M10)."""
        variants = scan_variants(text)
        return [n for n, p in _INJECTION.items() if any(p.search(v) for v in variants)]


TEXT_TYPES = {".txt": "text/plain", ".md": "text/markdown", ".markdown": "text/markdown"}


def extract_text(raw: bytes, filename: str, mime: str) -> str:
    """Raises UnicodeDecodeError for non-UTF-8 text and ValueError for unsupported types."""
    name = filename.lower()
    if name.endswith(".pdf") or mime == "application/pdf":
        reader = PdfReader(io.BytesIO(raw))
        return "\n\n".join((page.extract_text() or "") for page in reader.pages).strip()
    if any(name.endswith(ext) for ext in TEXT_TYPES) or mime in ("text/plain", "text/markdown"):
        return raw.decode("utf-8")
    raise ValueError(f"unsupported note type: {filename} ({mime})")
