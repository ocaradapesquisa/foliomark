"""Exercise installed/frozen application paths with synthetic, citation-aware files."""
import argparse
import json
import queue
import sys
import tempfile
import traceback
from pathlib import Path
from zipfile import ZipFile
import pymupdf
from runtime_paths import is_frozen, app_dir
from marker_desktop import Engine
from hybrid_ocr import find_tesseract
from ocr_languages import installed_languages


def run_tests(require_ocr=False, require_markdown=True):
    report = {"version": "5.9", "frozen": is_frozen(), "python": sys.version.split()[0],
              "application_directory": str(app_dir()), "checks": []}
    def check(name, fn):
        try:
            detail = fn()
            report["checks"].append({"name": name, "passed": True, "detail": detail})
        except Exception:
            report["checks"].append({"name": name, "passed": False, "detail": traceback.format_exc()})

    with tempfile.TemporaryDirectory(prefix="Foliomark selftest ") as temp:
        root = Path(temp)
        src = root / "citation é.pdf"
        with pymupdf.open() as doc:
            for word in ("ALPHA", "BRAVO"):
                page = doc.new_page()
                page.insert_text((70, 120), f"Reference {word} is on its own source page.", fontsize=18)
            doc.save(src)
        original = src.read_bytes()
        options = dict(engine="Automatic", mode="fast", pages=True, headers=True, footers=True,
                       no_images=True, labels=True, numbering="Ambas", bold=True, italic=True,
                       underline=True, scripts=True, yaml=True, quality=True, autofix=True,
                       restore=True, headings=True, lists=True, notes=True, ocr_assist=False,
                       performance_profile="Academic")
        def convert(path, label, mode="Automatic", rules=None, layout="full"):
            target = root / (label + ".md")
            events = queue.Queue()
            opts = dict(options, engine=mode, pdf_layout_mode=layout)
            Engine(events).convert((label, path, rules or {}, target), None, root, opts)
            messages = list(events.queue)
            if not target.is_file() or not any(item[0] == "done" and item[2].startswith("Completed") for item in messages):
                raise RuntimeError(repr(messages))
            return target.read_text(encoding="utf-8")
        def check_pdf(mode, layout="full"):
            text = convert(src, mode.replace(" ", "-")+"-"+layout, mode, {1: 11}, layout)
            for page, number, word in [(1, 11, "ALPHA"), (2, 12, "BRAVO")]:
                expected = f"[Página do PDF: {page} | Página editorial (manual): {number}"
                if expected not in text or word not in text:
                    raise AssertionError(text)
            if text.index("ALPHA") >= text.index("BRAVO") or src.read_bytes() != original:
                raise AssertionError("Source order or bytes changed")
            if mode=="PyMuPDF4LLM":
                report_line=next((l for l in text.splitlines() if l.startswith("pdf_layout_report: ")),None)
                if not report_line:
                    raise AssertionError("Missing worker layout report")
                layout_report=json.loads(report_line.split(": ",1)[1])
                assert layout_report["requested"]==layout and layout_report["effective"]==layout,layout_report
                assert sum(layout_report[key] for key in ("geometry_pages","neural_pages","structural_pages","no_text_pages"))==2,layout_report
                if layout=="geometry":
                    assert layout_report["geometry_pages"]==2,layout_report
                if layout=="full":
                    assert layout_report["neural_pages"]==2,layout_report
                return layout_report
            return "Two physical pages; manually anchored editorial pages 11, 12; source unchanged."
        check("PDF columns worker", lambda: check_pdf("PyMuPDF - columns"))
        if require_markdown:
            check("PyMuPDF4LLM full", lambda: check_pdf("PyMuPDF4LLM","full"))
            check("PyMuPDF4LLM geometry", lambda: check_pdf("PyMuPDF4LLM","geometry"))
            check("PyMuPDF4LLM adaptive", lambda: check_pdf("PyMuPDF4LLM","adaptive"))
        def native_docx():
            path = root / "word.docx"
            with ZipFile(path, "w") as z:
                z.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>WORDTEST</w:t></w:r></w:p></w:body></w:document>')
            text = convert(path, "docx")
            if "WORDTEST" not in text:
                raise AssertionError(text)
            return "Native Open XML conversion, no Word or Marker"
        check("Native DOCX", native_docx)
        def native_epub():
            path = root / "book.epub"
            with ZipFile(path, "w") as z:
                z.writestr("mimetype", "application/epub+zip")
                z.writestr("META-INF/container.xml", '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="book.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
                z.writestr("book.opf", '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Test</dc:title><dc:identifier id="id">test</dc:identifier></metadata><manifest><item id="p" href="p.xhtml" media-type="application/xhtml+xml"/></manifest><spine><itemref idref="p"/></spine></package>')
                z.writestr("p.xhtml", '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Test</title></head><body><p>EPUBTEST</p></body></html>')
            text = convert(path, "epub")
            if "EPUBTEST" not in text:
                raise AssertionError(text)
            return "Native EPUB conversion, no fabricated editorial folio"
        check("Native EPUB", native_epub)
        tess = find_tesseract()
        if tess or require_ocr:
            def check_ocr():
                assert tess, "Tesseract executable missing"
                langs = installed_languages(tess)
                if require_ocr and not {"eng", "por", "spa", "fra", "deu", "ita", "lat"}.issubset(langs):
                    raise RuntimeError(f"Bundled languages missing: {langs}")
                if require_ocr and is_frozen() and not Path(tess).resolve().is_relative_to(app_dir().resolve()):
                    raise RuntimeError("OCR resolved outside the portable folder")
                image = root / "ocr.png"
                with pymupdf.open(src) as doc:
                    doc[0].get_pixmap(matrix=pymupdf.Matrix(3, 3), alpha=False).save(image)
                text = Engine(queue.Queue()).run_light_ocr("ocr", src, Path(tess), image,
                                                            root / "ocr-result", 6, 216, "eng")
                if "ALPHA" not in text:
                    raise AssertionError(text)
                return {"languages": langs, "recognition": "ALPHA"}
            check("Tesseract actual OCR", check_ocr)
        else:
            report["ocr"] = "Optional Tesseract unavailable; not exercised"
    report["passed"] = all(x["passed"] for x in report["checks"])
    return report


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--report", type=Path)
    p.add_argument("--require-ocr", action="store_true")
    p.add_argument("--skip-markdown", action="store_true", help="Source development only; never used for release")
    args = p.parse_args()
    report = run_tests(args.require_ocr, not args.skip_markdown)
    result = json.dumps(report, ensure_ascii=False, indent=2)
    if args.report:
        args.report.write_text(result, encoding="utf-8")
    print(result)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
