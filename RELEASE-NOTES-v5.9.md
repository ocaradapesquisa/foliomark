# Foliomark v5.9 - Windows portable build

This version concentrates on standalone distribution rather than changing
conversion algorithms.

- PyInstaller OneDir distribution with shared runtime, a windowed launcher
  and a private-purpose console worker for PDF conversion.
- No dependency on a system Python installation in the portable build.
- Built-in drag and drop with tkinterdnd2.
- Bundled Tesseract (full build) with seven recognition languages and
  local TSV OCR. Marker remains an external, optional dependency for
  PDF OCR and required where the selected input is routed to Marker.
- Safe resolution of bundled paths and isolation of third-party DLL search
  paths when starting external programs.
- Windows build workflow with source regression tests, frozen PDF/DOCX/EPUB/OCR
  smoke tests, a GUI/drag-drop test and SHA-256 artifact checksum.
- Existing physical and editorial page references, quality validation,
  Academic profile, flat output folder, and original filename handling retained.
- English interface, dark mode, maximized start and no console window.
- No new conversion engines, no persistent conversion history.

## Build status

The source and build configuration are prepared; a Windows build must run
successfully before publishing the portable ZIP. Fourteen Linux source regressions
and a local smoke test (PDF geometry, DOCX, EPUB and real Tesseract OCR) passed; the pinned Windows Markdown runtime and
frozen executable require the included Windows verification.
