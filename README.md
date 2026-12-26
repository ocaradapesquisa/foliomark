# Foliomark

**Preserving sources, empowering research.**

Foliomark is a local document-to-Markdown converter for scientific research, academic writing, digital libraries, and AI-assisted document workflows.

Its main goal is to keep extracted text connected to its source: preserving physical page boundaries, identifying printed page numbers when supported by evidence, and distinguishing observed pagination from inferred or manually supplied references. Foliomark is a document parser, not a substitute for checking quotations against the original.

**Current public release:** 5.7.0 - Windows 11.

Download the release ZIP from the repository's **Releases** section, or download the source from the **Code** tab.

<!-- Maintainer: upload the actual Windows screenshot to docs/screenshots/interface.png, then uncomment the section below. -->
<!--
## Screenshot

![Foliomark 5.7 desktop interface](docs/screenshots/interface.png)
-->

## Features

- Local conversion to Markdown with page-level traceability.
- Physical PDF page numbering and printed (editorial) folios, including Arabic and Roman numerals.
- Clearly marked inferred, OCR-confirmed, manual, and unidentified folios.
- Optional YAML metadata, including page-number provenance and conversion settings.
- Page-local structure recovery, with conservative handling of columns, headings, contents, bibliographic rows, footnotes, and formatting.
- Multilingual selective OCR with Tesseract and optional Marker fallback.
- Native EPUB parsing with reading order, embedded page-break landmarks, section anchors, internal notes, and links.
- Batch processing, configurable parallel jobs, and flat Markdown output using original filenames when available.
- Safe filename conflict handling and recovery of completed output after a save failure.
- Dark Windows desktop interface, session log, and no persistent conversion history.

## Supported documents and engines

| Input | Engine in Automatic mode | Citation considerations |
| --- | --- | --- |
| PDF | PyMuPDF4LLM with optional selective OCR | Physical PDF pages and editorial folios where supported |
| EPUB | Native parser | Embedded page labels, or structural section/file locators when no page map exists |
| DOCX, XLSX, PPTX | Marker (with additional format dependencies) | Office conversion does not guarantee printed pagination |
| Other supported images and documents | Marker | Page correspondence depends on the input format |

Additional selectable engines include PyMuPDF4LLM, PyMuPDF - columns, Marker, and EPUB - native. For Office documents requiring reliable printed pagination, export the authoritative edition to PDF first.

## Installation

Foliomark 5.7 uses Python and separately installed document/OCR engines. There is no proprietary installer and the release does not bundle OCR models or executables.

**[Read the complete Windows installation guide](docs/INSTALLATION.md)** for the setup commands, separate virtual environments, Tesseract language data, Marker configuration, and troubleshooting.

### Quick start (Windows PowerShell)

For a fresh Windows 11 x64 installation with standard CPython 3.14 and Tkinter, extract the release ZIP, then open PowerShell in the extracted folder.

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Recent PyMuPDF 2.x distributions include the former PyMuPDF4LLM conversion API. The requirements file selects the 2.3 baseline; the existing Foliomark code can also reuse a working separate PyMuPDF4LLM environment. If your existing installation works, do not upgrade it unnecessarily.

To use the optional OCR-assisted PDF workflow, install [Tesseract](https://tesseract-ocr.github.io/tessdoc/Installation). Install [Marker](https://github.com/datalab-to/marker) separately only if you need its fallback OCR or additional formats.

Double-click `Start-Foliomark.vbs` to launch the graphical interface. If you downloaded an older release ZIP that lacks the new requirements file, follow the installation guide's direct pip command.

> The precise Windows dependency setup has not yet been validated on a clean Windows 11 machine. See the guide for compatibility checks before converting a large document.

## Getting started

1. Add the documents to the queue.
2. Select the destination folder.
3. Under **Conversion settings**, select **Automatic** and the **Academic** performance profile.
4. Set **Page numbering** to **Both** for PDFs and leave YAML metadata enabled.
5. Configure the Tesseract and Marker executable paths if you intend to use them.
6. Start with a small representative document, review the output and session log, then convert a larger collection.

For scanned books, check that the reading order and reported folios match the original before citing the output. Press **F11** for fullscreen, **Esc** to return, and **F8** to open the log.

## Performance profiles

| Profile | Purpose |
| --- | --- |
| **Academic** (default) | Citation-first: preserve existing text; OCR missing text and uncertain folios without routine lexical OCR rewriting. |
| Fast | Targeted Tesseract without independent scan audit or Marker PDF fallback. |
| Balanced | Risk-based OCR audit with selected independent verification and bounded follow-up. |
| Precision | Broader scan audit and additional OCR confirmation. |
| Custom | User-selected OCR audit and fallback switches. |

Profiles concern the PDF workflow and are distinct from the standalone Marker engine's own conversion mode.

## Page numbering and reference integrity

Example output for a PDF, in the application's current page-marker format:

```md
[Página do PDF: 45 | Página editorial (lida na camada textual): 11]
```

The physical page is **45** in the converted PDF. The printed editorial page is **11**, read from the source text layer. A different edition or an extracted PDF can have a different physical page index.

When a printed number is inferred, unidentified, or manually supplied, the markers and optional YAML describe its provenance. Inference is not proof. Use **Printed page numbers…** to define sections when you have independently verified the pagination, for example:

```text
10:viii; 35:1
```

This sets physical page 10 to Roman folio viii and physical page 35 to Arabic folio 1. A rule such as `50:-` resumes automatic detection from physical page 50.

For EPUBs with no declared static page map, Foliomark uses structural locators rather than creating fictitious printed folios.

## Recovery after a save error

Foliomark rechecks the output filename at the end of a conversion. If the name is occupied, it selects a numbered alternative without overwriting the existing file.

If final publication fails for another reason after conversion is complete, the application retains the converted Markdown and linked image assets in a recovery folder. Use **Recover save…** and follow the manifest path in the session log. Only the publication step is retried, not the document conversion. See the [installation guide](docs/INSTALLATION.md#recover-a-completed-conversion) for detailed steps.

## Known limitations

- Existing OCR text may contain spelling, character, or segmentation errors. Page-level traceability does not prove the accuracy of the transcription.
- Complex tables, columns, running headings, footnotes, and unusual page-number layouts can require manual review.
- EPUB labels are those declared by the EPUB source and may not correspond to a print edition. DRM-protected files are not decrypted.
- Office files have no guaranteed stable printed pagination; use PDFs when that correspondence matters.
- Marker and Tesseract require compatible local installations. Some Marker modes need additional inference software and models.
- Twelve automated regression test suites passed for the 5.7 development version using synthetic inputs and mocked third-party conversion/OCR calls where necessary. Real-world Windows testing and more diverse book layouts remain important.

## License and third-party components

See the repository's LICENSE file for the Foliomark source-code license. External engines and model weights are separately licensed. Review the [PyMuPDF licensing terms](https://pymupdf.io/licensing), [Marker licensing information](https://github.com/datalab-to/marker#commercial-usage), and [Tesseract project](https://github.com/tesseract-ocr/tesseract) for your intended use. Foliomark does not include the external engines, models, or third-party sample books.

---

**Foliomark - Preserving sources, empowering research.**
