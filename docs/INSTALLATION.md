# Installing Foliomark 5.9 from source on Windows 11

For the standalone distribution, see [Windows build instructions](BUILD-WINDOWS.md). This guide applies to source mode only.

[Back to the project overview](../README.md)

## Requirements at a glance

| Component | Required? | Purpose |
| --- | --- | --- |
| Standard 64-bit CPython with Tkinter | Yes | Desktop application |
| PyMuPDF 2.3 / integrated PyMuPDF4LLM | For PDFs | PDF parsing, conversion, and page verification |
| Tesseract OCR 5 | Recommended for scans | Local selective OCR and uncertain folio checks |
| Marker 2.2.x | Optional | Fallback OCR and conversion of additional document types |
| TkinterDnD2 | Optional | Drag-and-drop support |

The native DOCX and EPUB parsers use Python's standard library. They require no Word, LibreOffice, python-docx, WeasyPrint, Marker or extra Python package. No cloud account is necessary for this local workflow; internet access is needed to download packages and possibly Marker model weights before offline use. A CPU is sufficient for the basic workflow. Disk, RAM and run time vary with document size, number of simultaneous jobs and models.

**For a fresh installation**, standard Windows x64 CPython 3.14 is recommended for the Foliomark and PDF environments. Use a separate Python 3.12 environment for Marker as a compatibility-oriented starting point. These are documented setup recommendations, not a clean-machine Windows validation matrix; check the executable and PDF smoke tests below. If you already have working environments, keep them.

## 1. Download and extract Foliomark

Download the ZIP from the repository's Releases section. Extract all files into a writable folder, for example `C:\Foliomark`. Keep `Start-Foliomark.vbs`, `launch.pyw` and all Python modules together.

Open PowerShell in that folder. The examples below assume the current directory is the Foliomark source folder. They use the virtual environment's Python directly; PowerShell script-activation permission is not required.

## 2. Install Python and the core PDF dependencies

Download standard CPython for Windows from [python.org](https://www.python.org/downloads/windows/). Use the regular 64-bit build with Tcl/Tk support, not the embedded distribution or the experimental free-threaded build. A second CPython version can coexist with Python 3.14.

Check your Python installation:

```powershell
py -3.14 --version
py -3.14 -m tkinter
```

The second command opens a Tkinter test window. Close it when done.

For native DOCX/EPUB alone, standard Python with Tkinter is sufficient; you can skip PDF requirements and optional OCR engines. For PDFs, create a dedicated virtual environment:

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

If the source ZIP does not contain the requirements file, use this equivalent command:

```powershell
.\.venv\Scripts\python.exe -m pip install "pymupdf==2.3"
```

PyMuPDF 2.3 contains the former PyMuPDF4LLM implementation. See the [PyMuPDF documentation](https://pymupdf.readthedocs.io/en/latest/) and [PyMuPDF 2.3 release](https://pypi.org/project/pymupdf/2.3/). The earlier standalone PyMuPDF4LLM package is no longer needed for a fresh 2.x installation; do not mix it with an older PyMuPDF install in an existing environment without checking compatibility.

Check that Foliomark can locate the Markdown conversion function and generate a page chunk:

```powershell
.\.venv\Scripts\python.exe -c "import tkinter, pymupdf; from alternate_engine import markdown_function; d=pymupdf.open(); p=d.new_page(); p.insert_text((72,72),'Foliomark PDF test.'); chunks=markdown_function()(d,page_chunks=True,use_ocr=False,show_progress=False); assert len(chunks)==1 and 'Foliomark PDF test.' in chunks[0]['text']; print('PDF test OK')"
```

### Keep an existing GUI environment separate when needed

If the application already works with a different Python environment, avoid modifying it just to install a newer PDF converter. Create or reuse a separate environment named `.pdf-venv` in the application folder:

```powershell
py -3.14 -m venv .pdf-venv
.\.pdf-venv\Scripts\python.exe -m pip install --upgrade pip
.\.pdf-venv\Scripts\python.exe -m pip install "pymupdf==2.3"
```

Foliomark looks for the PDF Python executable in `.pdf-venv\Scripts\python.exe`, then in `%LOCALAPPDATA%\pdf_para_md\Scripts\python.exe`, then uses the GUI's Python. The GUI environment must also have `pymupdf` installed for PDF analysis and page validation. Do not install the unrelated package named `fitz`.

Optional drag-and-drop, in the GUI environment only:

```powershell
.\.venv\Scripts\python.exe -m pip install tkinterdnd2
```

The app works with file selection even when TkinterDnD2 is not installed.

## 3. Install Tesseract OCR (recommended)

For text-based PDFs, Foliomark mainly uses the existing text layer. Tesseract is useful when scanned pages lack usable text or when printed folios need additional verification.

1. Open the [Tesseract installation guide](https://tesseract-ocr.github.io/tessdoc/Installation).
2. Download a Windows installer from the [UB Mannheim Tesseract distribution](https://github.com/UB-Mannheim/tesseract/wiki), as linked by the Tesseract project.
3. Install the OCR engine and language data for your documents.

A typical location is:

```text
C:\Program Files\Tesseract-OCR\tesseract.exe
```

Verify it in PowerShell:

```powershell
& "C:\Program Files\Tesseract-OCR\tesseract.exe" --version
& "C:\Program Files\Tesseract-OCR\tesseract.exe" --list-langs
```

Examples of language models: `eng` (English), `por` (Portuguese), `spa` (Spanish), `fra` (French), `deu` (German), `ita` (Italian), and `lat` (Latin). Install only the ones you need, using the installer or the official language data distribution. Tesseract is not a pip dependency.

In Foliomark, use **Browse…** beside **Tesseract executable** if automatic detection fails. In Conversion settings, choose **Auto** or select several installed languages (e.g. `eng+por+fra`). Auto loads installed eligible language models together; it does not automatically detect the language of each passage. Extra languages can increase processing time.

## 4. Install Marker (optional)

Marker is used for supplementary OCR when enabled and available, and as the conversion engine for XLSX, PPTX and other supported non-PDF documents. It is not mandatory for native DOCX, native EPUB or ordinary PyMuPDF-based PDF conversion.

See the [Marker installation and usage documentation](https://github.com/datalab-to/marker#installation) and [Marker 2.2.1 release on PyPI](https://pypi.org/project/marker-pdf/2.2.1/). Newer Marker releases may change their requirements and CLI. Use a compatible release that accepts `--mode fast`, `--paginate_output`, and the requested Markdown output flags.

If Marker already works on your computer, reuse its executable. Otherwise, install a standard Python 3.12 runtime if not available, then create a separate environment from the Foliomark folder:

```powershell
py -3.12 -m venv .marker-venv
.\.marker-venv\Scripts\python.exe -m pip install --upgrade pip
.\.marker-venv\Scripts\python.exe -m pip install -r requirements-marker.txt
```

The optional requirements file uses `marker-pdf[full]==2.2.1`, including extra document-format dependencies. If the release ZIP does not contain the requirements file, run `.\.marker-venv\Scripts\python.exe -m pip install "marker-pdf[full]==2.2.1"` instead. If you only need the basic PDF/scan fallback, you can instead install:

```powershell
.\.marker-venv\Scripts\python.exe -m pip install "marker-pdf==2.2.1"
```

Install any additional upstream prerequisites required by your platform as described by Marker. The first conversion may download model files. Keep the Marker environment separate to avoid dependency conflicts and leave the core environment unchanged.

Verify the installed executable and options:

```powershell
.\.marker-venv\Scripts\marker_single.exe --help
```

In Foliomark, click **Browse…** beside **Marker executable** and select `<your Foliomark folder>\.marker-venv\Scripts\marker_single.exe` (or your existing Marker executable). Use Marker **fast** for the local CPU workflow. Balanced/VLM modes can require additional backend configuration; follow the upstream instructions before enabling them.

DOCX is handled natively in Automatic mode. No WeasyPrint installation is required. If you explicitly select Marker for DOCX and observe a missing libgobject-2.0-0 error, use Automatic or DOCX - native instead. Marker may require [extra native Windows libraries](https://doc.courtbouillon.org/weasyprint/stable/first_steps.html#installation) for its own document renderer; this is not a native DOCX requirement.

Marker's full-format output is not proof of print pagination. If a citation must reference a particular printed Word or Excel page, first export the authoritative document to PDF.

## 5. Launch the desktop application

Double-click `Start-Foliomark.vbs`. The launcher uses `.venv\Scripts\pythonw.exe` if present, then the existing `C:\Marker\.venv\Scripts\pythonw.exe`, then `pyw -3`. There is no persistent console window.

If Windows Script Host is disabled, run the GUI directly from PowerShell:

```powershell
& ".\.venv\Scripts\pythonw.exe" ".\launch.pyw"
```

If troubleshooting startup, use the console version to see exceptions:

```powershell
.\.venv\Scripts\python.exe marker_desktop.py
```

## 6. First conversion

- Add a small PDF with known printed page numbers.
- Choose an output folder outside the source directory, with enough free space.
- Select **Automatic**, **Academic**, and page numbering **Both**.
- Keep YAML metadata enabled, and configure OCR only if needed.
- Start with one parallel job; increase concurrency only after confirming speed and memory usage.
- Compare the output text and page markers with the source PDF. Review the session log before scaling up.

The program saves Markdown in the chosen folder. It uses the original document's base filename unless an existing file or asset directory requires a numbered alternative.

## Recover a completed conversion

If the session log reports a recoverable save failure after conversion, preserve the indicated `.foliomark-temp-*` directory.

1. Click **Recover save…**.
2. Select the `foliomark-recovery.json` file from the directory listed in the session log.
3. Choose an accessible output directory outside the retained folder.
4. Verify the resulting Markdown and image files. Only then delete the retained recovery directory manually.

This is recovery of completed output, not a resume mechanism for an interrupted extraction. If the manifest cannot be written, the log identifies the retained output location; preserve that folder rather than deleting it.

## Troubleshooting

| Problem | What to check |
| --- | --- |
| Missing PyMuPDF | Confirm which Python launches the GUI; install it in that environment. |
| The Markdown function is unavailable | Run the PDF smoke test; check for conflicting old PyMuPDF/PyMuPDF4LLM packages and prefer a separate clean PDF environment. |
| No Tesseract executable | Install Tesseract separately and select the full executable path. |
| OCR language model not installed | Run `tesseract.exe --list-langs` and install the missing training data. |
| Marker not found or unsupported CLI option | Select the correct `marker_single.exe`; check `--help` in the separate Marker environment. |
| Unidentified editorial pagination | Use **Analyze PDF**; compare the original printed pages and supply verified manual anchors if necessary. |
| Complex tables or repeated headings | Compare the geometrical result with the source. Some ambiguity is intentionally kept for review. |
| Conversion is slow | Prefer Academic and fewer parallel jobs; avoid whole-page OCR on acceptable text layers. |
| Save error | Use the recovery manifest and a different accessible output folder. |

## Third-party documentation

- [Python for Windows](https://docs.python.org/3.14/using/windows.html)
- [PyMuPDF documentation](https://pymupdf.readthedocs.io/en/latest/)
- [Tesseract OCR](https://tesseract-ocr.github.io/tessdoc/)
- [Marker](https://github.com/datalab-to/marker)
- [TkinterDnD2](https://pypi.org/project/tkinterdnd2/)

Third-party components and models retain their own licenses. Verify the applicable terms for your research or distribution.
