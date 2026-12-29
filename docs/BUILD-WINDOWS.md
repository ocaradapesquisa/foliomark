# Build Foliomark 5.9 for Windows

## Recommended: one-folder distribution

Windows must run the PyInstaller build. Foliomark's interface and PDF worker
share one runtime, rather than making two standalone packages. The download
is a single ZIP; the extracted distribution is a folder.

```text
Foliomark/
  Foliomark.exe
  FoliomarkWorker.exe
  _internal/
  Tesseract-OCR/
    tesseract.exe
    ...DLLs...
    tessdata/
  PORTABLE-README.txt
  licenses/
```

Foliomark.exe is windowed; the worker is started with no console and its
progress is captured. OneFile would cause native libraries and model data to
be expanded into a temporary folder at startup and would complicate
the separately launched worker and OCR executables. OneDir is preferred.

## Build with GitHub Actions (no local Python setup required)

1. Extract the source ZIP. Upload or commit its contents to the root of the
   Foliomark repository. Keep existing LICENSE and screenshots; the new files
   do not define a new project license. Confirm that the hidden directory
   `.github/workflows/build-windows.yml` is included. For the GitHub web UI,
   create that file at its exact path if folder upload omits hidden items.
2. Open **Actions** in the repository. Select **Build Foliomark Windows portable**.
3. Select **Run workflow**, then the repository branch (usually main).
4. Once all steps are green, open the completed run and download the
   **Foliomark-v5.9-Windows-x64-Portable** artifact. GitHub wraps the portable ZIP
   and its SHA-256 checksum in the artifact download.
5. Extract the artifact; then extract the portable ZIP. Test it on a second,
   clean Windows 11 x64 machine without Python.
6. After verifying the result and applicable software licenses, create the
   GitHub Release and manually attach the actual portable ZIP and .sha256
   file. Leave the source code available. Do not publish a failed build.

The workflow builds on a Windows host; it also runs if the v5.9 tag is pushed.
It does not publish a Release automatically or require repository write access.
The diagnostic artifact contains available build/self-test output on failure.

## Build locally (maintainer)

Install a 64-bit CPython 3.13 interpreter. Python 3.14 may also be passed
explicitly if all packages provide compatible wheels. Install Tesseract
on the build host only. Open PowerShell in the source directory:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Build-Windows.ps1
```

If your existing Python is 3.14:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Build-Windows.ps1 -Python python.exe
```

Use an absolute executable path if `python.exe` refers to the wrong Python.
Pass `-TesseractDir "C:\Program Files\Tesseract-OCR"` to specify its location.
For an explicitly reduced digital-document package, add `-WithoutOcr`.
The build creates an isolated .build-venv and saves the final ZIP and checksum
in build-output/release/. It never modifies the source-mode .venv.

The full build downloads seven compact language models plus orientation data
from the official pinned Tesseract model repository at build time. The
user's ordinary conversion is offline. The build leaves Marker external.
Other language data can be placed under Tesseract-OCR/tessdata later.

If the build host has no usable Windows desktop, `-SkipGuiTest` skips only
the GUI smoke test. Do not publish that output without testing its GUI.

## Validation and distribution limits

- Existing regression scripts run before packaging.
- Frozen self-test verifies PDF physical/editorial references, correct page
  order and text, source immutability, native DOCX, native EPUB and actual
  Tesseract recognition (full build) with host PATH restricted.
- GUI test verifies window creation and drag-and-drop widgets.
- A clean Windows 11 end-user test remains important: open several actual
  documents, confirm correct folios, cancel a batch, check save recovery,
  verify Tesseract languages and, if installed, external Marker.
- XLSX/PPTX/images still require external Marker as in v5.8. Their pagination
  is not equivalent to a printed edition.
- Main release binaries are unsigned by default. No code signing or installer
  is created. Review dependency licenses and project licensing before
  binary publication (see THIRD-PARTY-NOTICES.md).

This is an executable-ready source/build distribution until the Windows
workflow succeeds. A Linux-made binary is not a Windows executable.
