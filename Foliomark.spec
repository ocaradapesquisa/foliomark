# Portable Windows GUI and console conversion worker, with one shared runtime.
from PyInstaller.utils.hooks import collect_all, copy_metadata
from importlib.util import find_spec
from pathlib import Path

root = Path(SPECPATH)
data = []
binaries = []
hidden = []
for package in ("pymupdf", "pymupdf4llm", "tkinterdnd2"):
    if find_spec(package) is None:
        continue
    d, b, h = collect_all(package, include_py_files=False)
    data += d
    binaries += b
    hidden += h
for distribution in ("PyMuPDF", "pymupdf4llm", "tkinterdnd2"):
    try:
        data += copy_metadata(distribution)
    except Exception:
        pass

# Analyze separately so the worker entry is not executed by the GUI.
a = Analysis([str(root / "gui_entry.py")], pathex=[str(root)], binaries=binaries,
             datas=data, hiddenimports=hidden, excludes=["torch", "tensorflow", "marker", "surya"],
             noarchive=False)
w = Analysis([str(root / "worker_entry.py")], pathex=[str(root)], binaries=binaries,
             datas=data, hiddenimports=hidden, excludes=["torch", "tensorflow", "marker", "surya"],
             noarchive=False)
gui = EXE(PYZ(a.pure), a.scripts, [], exclude_binaries=True, name="Foliomark",
          debug=False, bootloader_ignore_signals=False, strip=False, upx=False,
          console=False, contents_directory="_internal")
worker = EXE(PYZ(w.pure), w.scripts, [], exclude_binaries=True, name="FoliomarkWorker",
             debug=False, bootloader_ignore_signals=False, strip=False, upx=False,
             console=True, contents_directory="_internal")
coll = COLLECT(gui, worker, a.binaries, w.binaries, a.datas, w.datas, strip=False,
               upx=False, name="Foliomark")
