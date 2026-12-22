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


def test_document_pair_preview(vault, monkeypatch):
    from preview_documents import preview
    from test_knowledge_map import rebuild
    name = "Library/Rest Guide.pdf"
    (vault/name).write_bytes(pdf())
    (vault/TXT).write_text("unapproved")
    (vault/"Library/hidden/canary.txt").write_text("restricted")
    before = snapshot(vault)
    monkeypatch.setattr(docs, "_binary_snapshot", lambda *args, **kwargs: pytest.fail("attachment read"))
    assert preview([name, name, PDF, TXT, "Library/hidden/canary.txt", "../outside.pdf"]) == [
        {"status": "candidate", "file": name, "notes": [GUIDE]},
        {"status": "duplicate", "first": 1},
        {"status": "missing_file"},
        {"status": "missing_note", "file": TXT, "notes": []},
        {"status": "unavailable"}, {"status": "unavailable"}]
    assert run(vault)["state"] == "unconfigured"
    assert snapshot(vault) == before
    other = "Library/Rest Guide.md"
    (vault/other).write_text("second match")
    rebuild(vault)
    assert preview([name]) == [{"status": "ambiguous", "file": name, "notes": sorted([GUIDE, other])}]
    with pytest.raises(ValueError):
        preview([name] * 33)


def test_revoking_one_pair_preserves_other_citations(vault):
    (vault/PDF).write_bytes(pdf())
    (vault/TXT).write_text("Lavender field")
    approve(vault, PDF, TXT)
    before = snapshot(vault)
    assert len(run(vault, "lavender")["hits"]) == 2
    manifest = approve(vault, PDF)
    result = run(vault, "lavender")
    assert [source["file"] for source in result["sources"]] == [PDF]
    assert [hit["page"] for hit in result["hits"]] == [2]
    manifest.unlink()
    assert run(vault, "lavender")["state"] == "unconfigured"
    assert snapshot(vault) == before


def test_preview_cli(vault):
    import os
    import subprocess
    import sys

    name = "Library/Rest Guide.pdf"
    (vault/name).write_bytes(pdf())
    before = snapshot(vault)
    script = Path(__file__).resolve().parents[1] / "preview_documents.py"

    def invoke(data):
        return subprocess.run([sys.executable, str(script)], input=data, capture_output=True,
                              cwd=vault.parent, env=dict(os.environ), timeout=30)

    result = invoke(json.dumps([name]).encode())
    assert result.returncode == 0 and result.stderr == b""
    assert json.loads(result.stdout) == [{"file": name, "notes": [GUIDE], "status": "candidate"}]
    (vault/GUIDE).write_text("changed after indexing")
    for data in (json.dumps([name]).encode(), b"[" * 2000, b"[]" + b" " * 65535):
        result = invoke(data)
        assert result.returncode != 0 and result.stdout == b""
        assert result.stderr.strip() == b"Preview unavailable. Check the selection, scope and index."
    assert (vault/name).read_bytes() == before[name]
    assert not (vault.parent / "state/documents.json").exists()


def test_bounded_document_pilot(vault):
    """Exercise real extraction, with page labels fixed before any search."""
    from statistics import median
    from time import perf_counter
    from preview_documents import preview

    guide = "Library/Rest Guide.pdf"
    rail = "Library/Rail travel.txt"
    copy = "Library/Copy.pdf"
    bad = "Library/Broken.txt"
    missing = "Library/Missing.txt"
    denied = "Library/hidden/canary.txt"
    (vault/guide).write_bytes(pdf())
    (vault/copy).write_bytes(pdf())
    (vault/rail).write_text("Lavender railway. Café express.", encoding="utf8")
    (vault/bad).write_bytes(b"\xff\xfe")
    (vault/denied).write_text("restrictedword")
    (vault/TXT).write_text("unapprovedword")
    before = snapshot(vault)
    candidates = preview([guide, rail])
    assert [r["notes"] for r in candidates] == [[GUIDE], [TRIP]]
    assert run(vault)["state"] == "unconfigured"
    manifest = vault.parent / "state/documents.json"
    manifest.write_text(json.dumps({"root": str(vault), "documents": [
        {"note": TRIP if path == rail else GUIDE, "file": path}
        for path in (guide, rail, copy, bad, missing, denied)]}))
    first, second, text = (guide, GUIDE, 1), (guide, GUIDE, 2), (rail, TRIP, None)
    cases = {"marigold": {first}, "lavender": {second, text}, "lavender meadow": {second},
             "café": {text}, "marigold lavender": set(), "restrictedword": set(),
             "unapprovedword": set()}
    elapsed = []
    hits = 0
    for query, expected in cases.items():
        start = perf_counter()
        result = run(vault, query)
        elapsed.append(round((perf_counter() - start) * 1000, 1))
        assert result["state"] == "ready" and not result["more"]
        sources = result["sources"]
        assert [s["status"] for s in sources] == [
            "processed", "processed", "duplicate", "failed", "missing", "unavailable"]
        assert sources[0]["counts"] == {"text": 2} and sources[1]["counts"] == {"text": 1}
        assert sources[2]["original"] == 0
        actual = [(sources[h["source"]]["file"], sources[h["source"]]["note"], h["page"])
                  for h in result["hits"]]
        assert set(actual) == expected and len(actual) == len(expected)
        hits += len(actual)
    manifest.unlink()
    assert run(vault, "lavender")["state"] == "unconfigured"
    assert snapshot(vault) == before
    print(json.dumps({"queries": len(cases), "correct_hits": hits, "latency_ms": elapsed,
                      "median_ms": median(elapsed), "max_ms": max(elapsed)}))
