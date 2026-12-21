"""Disposable attachments only. Build a real two-page PDF without a writer dependency."""
import json
from pathlib import Path

import pytest

from services import documents as docs
from test_knowledge_map import GUIDE, TRIP, km, snapshot, vault as fixture_vault  # noqa: F401


@pytest.fixture
def vault(request):
    return request.getfixturevalue("fixture_vault")

PDF = "Library/sample.pdf"
TXT = "Library/sample.txt"


def pdf():
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               b"<< /Type /Pages /Count 2 /Kids [3 0 R 5 0 R] >>"]
    for num, word in [(4, "Marigold"), (6, "Lavender")]:
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 500 500] /Contents {num} 0 R "
                       "/Resources << /Font << /F1 7 0 R >> >> >>")
        objects[-1] = objects[-1].encode()
        content = f"BT /F1 20 Tf 50 300 Td ({word} meadow) Tj ET".encode()
        objects.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(content), content))
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    data = b"%PDF-1.4\n"
    refs = b"xref\n0 8\n0000000000 65535 f \n"
    for i, obj in enumerate(objects, 1):
        refs += b"%010d 00000 n \n" % len(data)
        data += b"%d 0 obj\n%s\nendobj\n" % (i, obj)
    return data + refs + b"trailer << /Size 8 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % len(data)


def approve(root, *paths):
    dest = root.parent / "state/documents.json"
    dest.write_text(json.dumps({"root": str(root), "documents": [
        {"file": path, "note": TRIP if path == TXT else GUIDE} for path in paths]}))
    return dest


def run(root, query="", **kwargs):
    return km.knowledge_map(root, dict(action="documents", query=query, **kwargs))


def test_literal_document_search_keeps_urls_out_of_shared_terms(vault):
    second = "Library/link.txt"
    (vault/TXT).write_text("Map https://example.org/archive/download.pdf")
    (vault/second).write_text("Pottery https://example.org/archive/download.pdf")
    approve(vault, TXT, second)
    result = run(vault, "download")
    assert len(result["hits"]) == 2 and result["topics"] == []


def test_citations(vault):
    assert run(vault)["state"] == "unconfigured"
    (vault/PDF).write_bytes(pdf())
    (vault/TXT).write_text("Lavender field")
    (vault/"Library/copy.pdf").write_bytes(pdf())
    approve(vault, PDF, TXT, "Library/copy.pdf")
    before = snapshot(vault)
    data = run(vault, "lavender")
    assert data["state"] == "ready", data
    assert data["sources"][0]["counts"] == {"text": 2}
    assert data["sources"][2]["original"] == 0
    assert data["topics"] == [("lavender", 2)]
    assert sorted((x["source"], x["page"]) for x in data["hits"]) == [(0, 2), (1, None)]
    assert snapshot(vault) == before


def test_errors(vault):
    (vault/PDF).write_bytes(b"not a PDF")
    approve(vault, PDF, TXT, "Library/hidden/canary.txt", "https://invalid/path.pdf",
            "Library/../other.pdf", "Library/secrets.txt", "Journal/day.txt")
    result = run(vault)
    assert [s["status"] for s in result["sources"]] == ["failed", "missing"] + ["unavailable"] * 5
    assert "canary" not in str(result)
    assert run(vault, file=PDF)["state"] == "unavailable"


def test_limits(vault, monkeypatch):
    monkeypatch.setattr(docs, "MAX_BYTES", 8)
    (vault/TXT).write_bytes(b"A" * 9)
    approve(vault, TXT)
    assert run(vault)["sources"] == [{"status": "oversize"}]


@pytest.mark.parametrize("change", ["approval", "attachment", "note", "policy"])
def test_revoke(vault, monkeypatch, change):
    dest = approve(vault, TXT)
    (vault/TXT).write_text("confidential")
    original = docs.search

    def race(db, query):
        data = original(db, query)
        assert data["hits"]
        if change == "approval":
            dest.unlink()
        elif change == "attachment":
            (vault/TXT).write_text("replacement!")
        elif change == "note":
            (vault/TRIP).write_text("new")
        else:
            config = Path.home() / km.CONFIG
            config.write_text(config.read_text().replace("Library/hidden", TXT))
        return data

    monkeypatch.setattr(docs, "search", race)
    assert run(vault)["state"] in ("unavailable", "stale")
    monkeypatch.setattr(docs, "search", original)
    assert "confidential" not in str(run(vault))


def test_scan(vault):
    from PIL import Image, ImageDraw, ImageFont
    image = Image.new("RGB", (1100, 400), "white")
    ImageDraw.Draw(image).text((60, 120), "Lavender meadow", font=ImageFont.load_default(size=90), fill="black")
    image.save(vault/PDF, "PDF")
    approve(vault, PDF)
    assert run(vault)["sources"][0]["counts"] == {"scan_candidate": 1}
    data = run(vault, "lavender", ocr=True)
    if data["sources"][0]["counts"] == {"ocr_unavailable": 1}:
        pytest.skip("Local Tesseract unavailable")
    assert data["hits"][0]["method"] == "ocr", data


def test_live_denial(vault, monkeypatch):
    (vault/TXT).write_text("restricted")
    approve(vault, TXT)
    original = docs.index._open_probe

    def denied(path):
        if path == vault/TXT:
            raise PermissionError
        return original(path)

    monkeypatch.setattr(docs.index, "_open_probe", denied)
    assert run(vault)["sources"] == [{"status": "unavailable"}]


def test_manifest_and_ocr_defaults(vault, monkeypatch):
    dest = approve(vault, PDF)
    (vault/PDF).write_bytes(pdf())
    calls = []

    def parser(data, kind, ocr, deadline):
        calls.append(ocr)
        return {"total": 3, "pages": [["text", "Word"], ["scan_candidate", ""]]}

    monkeypatch.setattr(docs, "parse", parser)
    assert run(vault)["sources"][0]["omitted"] == 1
    assert run(vault, ocr="true")["state"] == "unavailable"
    dest.write_text('{"root":"wrong","documents":[]}')
    assert run(vault)["state"] == "unavailable"
    assert calls == [False]
