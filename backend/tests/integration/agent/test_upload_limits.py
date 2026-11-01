"""Upload limits (roadmap M10 10.7): oversized bodies are refused before parsing, PDFs must be
PDFs, and PDF text extraction runs in a subprocess with page, memory and time limits."""

import io
from typing import Any

from pypdf import PdfWriter
from sqlalchemy import text

from tests.integration.agent.test_api import clients  # noqa: F401 - fixture


def pdf(pages: int) -> bytes:
    w = PdfWriter()
    for _ in range(pages):
        w.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


async def upload(client: Any, name: str, body: bytes, mime: str) -> Any:
    return await client.post(
        "/api/v1/notes",
        files={"file": (name, body, mime)},
        data={"title": "t", "company": "AAPL"},
    )


async def notes(owner: Any) -> int:
    async with owner.connect() as c:
        return int((await c.execute(text("select count(*) from notes"))).scalar_one())


async def test_oversized_body_rejected_before_parsing(clients: dict[str, Any]) -> None:  # noqa: F811
    r = await upload(clients["ada"], "big.md", b"x" * (3 * 1024 * 1024), "text/markdown")
    assert r.status_code == 413 and r.json()["error"]["code"] == "payload_too_large"
    assert await notes(clients["owner"]) == 0


async def test_small_json_bodies_are_capped_too(clients: dict[str, Any]) -> None:  # noqa: F811
    r = await clients["ada"].post(
        "/api/v1/memories",
        content=b"{" + b" " * 200_000 + b"}",
        headers={"content-type": "application/json"},
    )
    assert r.status_code == 413


async def test_fake_pdf_rejected(clients: dict[str, Any]) -> None:  # noqa: F811
    r = await upload(clients["ada"], "x.pdf", b"MZ\x90\x00 not a pdf at all", "application/pdf")
    assert r.status_code == 415 and r.json()["error"]["code"] == "unsupported_media"


async def test_too_many_pages_rejected(clients: dict[str, Any]) -> None:  # noqa: F811
    app = clients["ada"]._transport.app
    app.state.settings = app.state.settings.model_copy(update={"max_pdf_pages": 5})
    r = await upload(clients["ada"], "long.pdf", pdf(6), "application/pdf")
    assert r.status_code == 413 and r.json()["error"]["code"] == "too_many_pages"


async def test_hanging_pdf_extraction_times_out(clients: dict[str, Any], monkeypatch: Any) -> None:  # noqa: F811
    from filing_analyst.notes import safety

    monkeypatch.setattr(safety, "PDF_WORKER", ["-c", "import time; time.sleep(30)"])
    app = clients["ada"]._transport.app
    app.state.settings = app.state.settings.model_copy(update={"pdf_timeout_s": 1.0})
    r = await upload(clients["ada"], "slow.pdf", pdf(1), "application/pdf")
    assert r.status_code == 422 and r.json()["error"]["code"] == "unreadable_pdf"


def text_pdf(line: str) -> bytes:
    """A minimal one-page PDF with one line of text (Helvetica), built by hand."""
    stream = f"BT /F1 12 Tf 20 100 Td ({line}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        xref,
    )
    return bytes(out)


async def test_a_real_pdf_still_extracts(clients: dict[str, Any]) -> None:  # noqa: F811
    from filing_analyst.notes.safety import extract_pdf

    assert "Zephyr margin view" in extract_pdf(text_pdf("Zephyr margin view"), 200, 20.0, 512)
    r = await upload(clients["ada"], "view.pdf", text_pdf("Zephyr margin view"), "application/pdf")
    assert r.status_code == 202, r.text


async def test_pdf_text_is_capped_like_text_notes(clients: dict[str, Any]) -> None:  # noqa: F811
    """Review M10 #4: a 19 KB PDF extracted to 5.3 MB of text; extracted text is capped too."""
    app = clients["ada"]._transport.app
    app.state.settings = app.state.settings.model_copy(update={"max_note_chars": 10})
    r = await upload(
        clients["ada"], "dense.pdf", text_pdf("far more than ten characters"), "application/pdf"
    )
    assert r.status_code == 413 and r.json()["error"]["code"] == "note_too_large"


async def test_uploads_are_rate_limited(clients: dict[str, Any]) -> None:  # noqa: F811
    app = clients["ada"]._transport.app
    app.state.settings = app.state.settings.model_copy(update={"rate_upload_per_user_per_min": 1})
    first = await upload(clients["ada"], "a.md", b"# a\nAAPL view", "text/markdown")
    second = await upload(clients["ada"], "b.md", b"# b\nAAPL view", "text/markdown")
    assert (first.status_code, second.status_code) == (202, 429)
