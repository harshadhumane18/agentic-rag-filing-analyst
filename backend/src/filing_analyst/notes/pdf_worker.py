"""PDF text extraction in a child process (M10 10.7):
`python -m filing_analyst.notes.pdf_worker MAX_PAGES MAX_CHARS MEMORY_MB` reads the PDF on stdin
and writes its text to stdout. It caps its own address space first thing (setrlimit here, not in
a preexec_fn: forking a multi-threaded API process and running code before exec can deadlock),
and the parent enforces the timeout, so a decompression bomb or a pathological file costs this
process, not the API.

Exit codes: 0 text written, 2 unreadable, 3 too many pages, 4 too much text.
"""

import io
import resource
import sys

from pypdf import PdfReader
from pypdf.errors import PyPdfError


def main() -> int:
    max_pages, max_chars, memory_mb = (int(a) for a in sys.argv[1:4])
    cap = memory_mb * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
    try:
        reader = PdfReader(io.BytesIO(sys.stdin.buffer.read()))
        if len(reader.pages) > max_pages:
            return 3
        parts, total = [], 0
        for page in reader.pages:  # stop as soon as the text is over the cap
            text = page.extract_text() or ""
            total += len(text) + 2
            if total > max_chars:
                return 4
            parts.append(text)
    except (PyPdfError, ValueError, MemoryError, RecursionError):
        return 2
    sys.stdout.write("\n\n".join(parts).strip())
    return 0


if __name__ == "__main__":
    sys.exit(main())
