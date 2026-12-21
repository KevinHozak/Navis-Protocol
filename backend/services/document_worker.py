"""Single-document child process. Receives bytes only, never a source pathname."""
import io
import json
from pathlib import Path
import subprocess
import sys

MAX_PAGES = 200
MAX_TEXT = 500_000
MAX_PAGE = 32_000


def ocr(page):
    candidates = (Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe"),
                  Path("/usr/bin/tesseract"), Path("/opt/homebrew/bin/tesseract"))
    engine = next((p for p in candidates if p.is_absolute() and p.is_file()), None)
    if not engine:
        return "ocr_unavailable", ""
    try:
        scale = min(2.5, 2400 / max(page.get_size()))
        image = page.render(scale=scale, grayscale=True).to_pil()
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        result = subprocess.run([str(engine), "stdin", "stdout", "-l", "eng"],
                                input=buffer.getvalue(), stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, timeout=8, check=True,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        text = result.stdout.decode("utf8").strip()
        return ("ocr", text) if text else ("ocr_empty", "")
    except Exception:
        return "ocr_failed", ""


def extract(data, enable_ocr):
    import pypdfium2 as pdf
    rows = []
    left = MAX_TEXT
    with pdf.PdfDocument(data) as doc:
        if not len(doc):
            raise ValueError
        for i in range(min(len(doc), MAX_PAGES)):
            if not left:
                break
            try:
                page = doc[i]
                try:
                    layer = page.get_textpage()
                    if layer.count_chars() > MAX_PAGE:
                        state, text = "limit", ""
                    else:
                        text = layer.get_text_bounded().strip()
                        if text:
                            state = "text"
                        elif enable_ocr:
                            state, text = ocr(page)
                        else:
                            state = ("scan_candidate" if any(page.get_objects(
                                filter=[pdf.raw.FPDF_PAGEOBJ_IMAGE])) else "no_text")
                finally:
                    page.close()
            except Exception:
                state, text = "failed", ""
            cleaned = " ".join(text.replace("\x00", " ").split())
            size = min(left, MAX_PAGE)
            rows.append([state if len(cleaned) <= size else state + "_partial", cleaned[:size]])
            left -= len(rows[-1][1])
        return {"total": len(doc), "pages": rows}


if __name__ == "__main__":
    try:
        print(json.dumps(extract(sys.stdin.buffer.read(), sys.argv[1] == "ocr")))
    except ImportError:
        print('{"error":"parser_unavailable"}')
    except Exception:
        print('{"error":"failed"}')
