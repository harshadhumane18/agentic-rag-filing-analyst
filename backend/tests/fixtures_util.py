import gzip
import json
from pathlib import Path
from typing import Any

SEC = Path(__file__).resolve().parent / "fixtures" / "sec"


def load_json(name: str) -> Any:
    return json.loads((SEC / name).read_text())


def filing_index() -> list[dict[str, str]]:
    return load_json("filings/index.json")  # type: ignore[no-any-return]


def filing_html(prefix: str) -> bytes:
    (row,) = [r for r in filing_index() if r["file"].startswith(prefix)]
    return gzip.decompress((SEC / "filings" / row["file"]).read_bytes())
