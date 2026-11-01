"""Basic note safety hooks (M6 replaces the implementations behind the same interfaces).

PiiRedactor: emails, phone numbers, US SSNs, Luhn-valid card numbers.
InjectionScanner: heuristic prompt-injection markers; flagged notes are still ingested.
"""

import re
import subprocess
import sys

from filing_analyst.agent.normalize import scan_variants

_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
_SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")
# A phone number is *formatted*: a leading + (international, any grouping), or a North American
# shape with separators or an area code in parentheses. A bare run of digits is a financial
# figure ("revenue was 391035000000 USD") or an id, never redacted.
_PHONE = re.compile(
    r"(?<![\w+,.$/-])(?:"
    r"\+\d{1,3}(?:[\s.-]?(?:\(\d{1,4}\)|\d{1,5})){1,5}"  # +14155550134, +44 (0)20 7946 0958
    r"|(?:1[\s.-])?(?:\(\d{3}\)\s?|\d{3}[\s.-])\d{3}[\s.-]\d{4}"  # 1-800-555-0134, (415) 555-0134
    r")(?![\w,.]\d|\w)"
)


def _phone_digits_ok(match: str) -> bool:
    return 8 <= len(re.sub(r"\D", "", match)) <= 15  # E.164 allows at most 15 digits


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
        text = sub(_PHONE, "PHONE", text, _phone_digits_ok)
        return text, count


class InjectionScanner:
    def scan(self, text: str) -> list[str]:
        """Pattern names found in the text or any de-obfuscated reading of it (M10)."""
        variants = scan_variants(text)
        return [n for n, p in _INJECTION.items() if any(p.search(v) for v in variants)]


TEXT_TYPES = {".txt": "text/plain", ".md": "text/markdown", ".markdown": "text/markdown"}


PDF_WORKER = ["-m", "filing_analyst.notes.pdf_worker"]  # tests swap in a stand-in


class PdfRejected(Exception):
    def __init__(self, reason: str) -> None:  # not_a_pdf | too_many_pages | unreadable
        super().__init__(reason)
        self.reason = reason


def is_pdf(filename: str, mime: str) -> bool:
    return filename.lower().endswith(".pdf") or mime == "application/pdf"


def extract_pdf(
    raw: bytes, max_pages: int, timeout_s: float, memory_mb: int, max_chars: int = 2_000_000
) -> str:
    """Text of a PDF, parsed in a child process that caps its own memory and its output, under a
    timeout (blocking: call it in a thread). Raises PdfRejected."""
    if not raw.startswith(b"%PDF-"):
        raise PdfRejected("not_a_pdf")
    try:
        done = subprocess.run(  # noqa: S603 - our own interpreter and module, no shell
            [sys.executable, *PDF_WORKER, str(max_pages), str(max_chars), str(memory_mb)],
            input=raw,
            capture_output=True,
            timeout=timeout_s,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise PdfRejected("unreadable") from exc
    if done.returncode == 3:
        raise PdfRejected("too_many_pages")
    if done.returncode == 4:
        raise PdfRejected("too_much_text")
    if done.returncode != 0:
        raise PdfRejected("unreadable")
    return done.stdout.decode("utf-8", errors="replace")


def extract_text(raw: bytes, filename: str, mime: str) -> str:
    """Raises UnicodeDecodeError for non-UTF-8 text and ValueError for unsupported types. PDFs
    go through extract_pdf (the upload route), never here."""
    name = filename.lower()
    if is_pdf(filename, mime):
        raise ValueError("PDFs are extracted by extract_pdf")
    if any(name.endswith(ext) for ext in TEXT_TYPES) or mime in ("text/plain", "text/markdown"):
        return raw.decode("utf-8")
    raise ValueError(f"unsupported note type: {filename} ({mime})")
