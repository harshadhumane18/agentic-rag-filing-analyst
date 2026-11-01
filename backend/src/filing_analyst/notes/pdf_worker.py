"""PDF text extraction in a child process (M10 10.7): `python -m filing_analyst.notes.pdf_worker
MAX_PAGES` reads the PDF on stdin and writes its text to stdout. The parent sets the memory limit
and the timeout, so a decompression bomb or a pathological file costs this process, not the API.

Exit codes: 0 text written, 2 unreadable, 3 too many pages.
"""

import io
import sys

from pypdf import PdfReader
from pypdf.errors import PyPdfError


def main() -> int:
    max_pages = int(sys.argv[1])
    try:
        reader = PdfReader(io.BytesIO(sys.stdin.buffer.read()))
        if len(reader.pages) > max_pages:
            return 3
        text = "\n\n".join((page.extract_text() or "") for page in reader.pages).strip()
    except (PyPdfError, ValueError, MemoryError, RecursionError):
        return 2
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
