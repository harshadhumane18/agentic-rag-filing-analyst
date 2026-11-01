"""What a model would read, so the injection guard scans that (M10 10.6).

Attackers hide instructions from pattern guards in ways a language model still reads:
zero-width and bidi characters, fullwidth or look-alike letters, s p a c e d letters, l33t
digits, or base64. `scan_variants` returns the text plus each de-obfuscated reading; the guard
matches its patterns against all of them. The variants are only ever scanned, never shown.
"""

import base64
import binascii
import re
import unicodedata

# Cyrillic and Greek letters that render like Latin ones (the common homoglyph attacks)
_CONFUSABLES = str.maketrans(
    {
        "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "у": "y", "х": "x", "і": "i",
        "ј": "j", "ѕ": "s", "ԁ": "d", "ӏ": "l", "һ": "h", "ԛ": "q", "ԝ": "w", "к": "k",
        "м": "m", "т": "t", "в": "b", "н": "h",
        "α": "a", "ε": "e", "ο": "o", "ρ": "p", "ν": "v", "ι": "i", "κ": "k", "τ": "t",
        "υ": "u", "χ": "x", "ω": "w",
    }
)  # fmt: skip
_LEET = str.maketrans(
    {"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s"}
)
_SPACED = re.compile(r"(?<=\b\w) (?=\w\b)")  # "i g n o r e" -> "ignore"
_B64 = re.compile(r"[A-Za-z0-9+/]{16,}={0,2}")
_WS = re.compile(r"\s+")


def _fold(text: str) -> str:
    t = unicodedata.normalize("NFKC", text)
    t = "".join(ch for ch in t if unicodedata.category(ch) != "Cf")
    return t.casefold().translate(_CONFUSABLES)


def normalize(text: str) -> str:
    """NFKC, invisible format characters (Unicode Cf) removed, casefolded, look-alikes folded,
    whitespace collapsed."""
    return _WS.sub(" ", _fold(text)).strip()


def decoded_variants(text: str) -> list[str]:
    """Base64 runs that decode to readable text."""
    out = []
    for m in _B64.finditer(text):
        run = m.group(0)
        try:
            raw = base64.b64decode(run + "=" * (-len(run) % 4), validate=True)
            decoded = raw.decode("utf-8")
        except (binascii.Error, UnicodeDecodeError):
            continue
        if decoded.isprintable() and sum(c.isalpha() for c in decoded) >= len(decoded) // 2:
            out.append(normalize(decoded))
    return out


def scan_variants(text: str) -> list[str]:
    n = normalize(text)
    # de-spacing runs before whitespace is collapsed: word gaps are the wider spaces
    despaced = _WS.sub(" ", _SPACED.sub("", _fold(text))).strip()
    variants = [text, n, despaced, n.translate(_LEET)]
    return list(dict.fromkeys(variants + decoded_variants(text)))
