"""Portable dispatch and path regression without needing Windows binaries."""
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import subprocess
import pymupdf
from marker_desktop import build_command
from runtime_paths import app_dir, pdf_worker, ocr_env
from hybrid_ocr import find_tesseract


def run():
    with TemporaryDirectory(prefix="Foliomark test ç ") as tmp:
        base = Path(tmp)
        worker = base / "FoliomarkWorker.exe"
        worker.touch()
        tess = base / "Tesseract-OCR" / ("tesseract.exe" if os.name == "nt" else "tesseract")
        tess.parent.mkdir()
        tess.touch()
        (tess.parent / "tessdata").mkdir()
        pdf = base / "Research é.pdf"
        stage = base / "result"
        with pymupdf.open() as doc:
            page = doc.new_page()
            page.insert_text((70, 200), "Example source reference.")
            doc.save(pdf)
        opts = dict(engine="PyMuPDF4LLM", no_images=True, headers=True, footers=True, pdf_layout_mode="adaptive")
        with patch.object(sys, "frozen", True, create=True), patch.object(sys, "executable", str(base / "Foliomark.exe")):
            assert app_dir() == base.resolve()
            assert pdf_worker() == worker.resolve()
            cmd = build_command(None, pdf, stage, opts)
            assert cmd[:3] == [str(worker.resolve()), "--pdf-worker", "pymupdf4llm"]
            assert cmd[3:5] == [str(pdf), str(stage)]
            assert "Foliomark.exe" not in cmd[0]
            assert all(flag in cmd for flag in ("--headers", "--footers", "--no-images"))
            assert cmd[cmd.index("--layout-mode")+1]=="adaptive"
            assert find_tesseract() == str(tess.resolve())
            assert ocr_env(tess)["TESSDATA_PREFIX"] == str(tess.parent.resolve() / "tessdata")
            worker.unlink()
            try:
                build_command(None, pdf, stage, opts)
            except RuntimeError as e:
                assert "Extract the entire portable ZIP" in str(e)
            else:
                raise AssertionError("Missing worker should fail explicitly")
        # Exercise console-worker dispatch and UTF-8 progress in source mode.
        result = subprocess.run([sys.executable, str(Path(__file__).parent / "worker_entry.py"),
                                 "--pdf-worker", "columns", str(pdf), str(stage),
                                 "--headers", "--footers", "--no-images"],
                                capture_output=True, encoding="utf-8", timeout=30)
        assert result.returncode == 0, result.stderr
        assert "Page 1/1 completed" in result.stdout
        assert "Example source reference" in (stage / pdf.stem / (pdf.stem + ".md")).read_text(encoding="utf-8")
    print("OK: portable root and worker dispatch, accented paths, portable OCR data, explicit missing worker, console progress.")


if __name__ == "__main__":
    run()
