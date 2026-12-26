# Foliomark v5.8 — Native DOCX conversion

**Preserving sources, empowering research.**

## Added

- Native offline DOCX-to-Markdown conversion using Python's standard library. No Office suite, Marker, WeasyPrint, python-docx or additional package is required for this path.
- Automatic engine selection routes DOCX to the native parser; the explicit DOCX - native option is also available.
- Saved layout boundaries, structural section/paragraph/table locators, section numbering declarations and source metadata.
- Source-linked footnotes and endnotes, common text styles, headings, tables with supported cell merges, optional headers, footers and embedded raster images.

## Reference integrity

- Saved layout segment ordinals are explicitly unverified; missing, stale or incomplete DOCX boundaries cannot establish printed page numbers. Manual breaks and cached page statistics do not become printed folios.
- If no saved boundaries exist, the parser uses structural locators instead of inventing pagination.
- Note IDs are source package IDs, not necessarily displayed note numbers. Use an authoritative PDF for verified page citations.

## Fixed

- Automatic DOCX conversion no longer depends on Marker’s WeasyPrint renderer and therefore avoids its missing libgobject-2.0-0 DLL error.
- Explicit Marker DOCX failures caused by missing WeasyPrint native libraries give an actionable native-mode hint.

## Compatibility and testing

- Existing PDF, EPUB, OCR, batch publication and recovery workflows remain in place. No new dependency for existing installations.
- 13 regression suites passed, including synthetic DOCX packages and actual application-worker integration; existing external engine calls are mocked where needed.
- Windows GUI/Office interoperability and diverse real-world DOCX layouts still require testing. Legacy .doc, XLSX/PPTX conversion and advanced Word layout are outside the new native DOCX path.

Extract all files into a new folder, reuse the existing Python environments, and launch Start-Foliomark.vbs.
