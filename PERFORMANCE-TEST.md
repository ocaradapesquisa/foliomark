# Foliomark 5.9 - PDF performance preview

This development update preserves the original engines, citation mapping,
post-conversion validation and selective OCR. It adds an independent choice
under **Conversion settings > PDF layout**.

- **Adaptive (default in this candidate)**: geometry-only PyMuPDF4LLM on
  clearly regular single-column prose pages; full neural layout for complex
  or indeterminate pages. Geometry candidates with weak text correspondence
  are retried with full layout, and the alternate is retained only when its
  measured source correspondence improves without sacrificing numeric tokens.
- **Geometry (fast)**: explicitly disables the neural layout module for
  a controlled comparison; inspect output carefully. Existing structural
  processing, physical and editorial markers, validation and OCR remain.
- **Full (neural)**: previous PyMuPDF4LLM layout path. Use as baseline.

These are routes through the same installed PyMuPDF4LLM engine, not additional
engines. The existing standalone PyMuPDF - columns engine is unchanged.
No layout mode is asserted to guarantee exact textual fidelity.

## Test on Windows

Replace the seven updated Python files in the root of dev-v5.9, not main;
leave the existing build workflow and OCR bugfix in place. The existing
push-triggered Windows workflow will build a new portable package.

Extract it to a separate folder. Use the same representative PDF, destination
and conversion/OCR/profile settings for three runs, changing only PDF layout.
Use separate output folders for the three versions.

1. Full (neural) - baseline, compare with the earlier 211-second run.
2. Geometry (fast) - fastest candidate, inspect citations and complex pages.
3. Adaptive - proposed balanced route.

Keep the session logs, and compare the same pages and editorial numbers,
quotations, headings, formatting, notes and tables. The session log records
PDF layout summary, PDF adaptive reasons and PDF worker timing, with actual
geometry/neural counts, preparation, routing validation and assembly. YAML,
when enabled, also records the layout mode and report.

The 15 source regression scripts passed locally. The installed Windows
PyMuPDF 2.3 implementation (unavailable in the Linux test environment) and
performance on real books remain to be validated by the existing Windows
workflow and the comparative runs. No speedup is promised before those tests.
