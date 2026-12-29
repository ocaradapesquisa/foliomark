Foliomark 5.9 - source-mode guide. For the portable build see docs/BUILD-WINDOWS.md.

FOLIOMARK 5.9 - WINDOWS 11
Preserving sources, empowering research.
================================

STARTING THE APP
Extract every file into a new folder. Do not delete the old version or
your existing Marker/Python virtual environments.
Double-click Start-Foliomark.vbs. It starts pythonw.exe instead of python.exe,
so there is no persistent Command Prompt window. The interface starts
maximized within the Windows work area, leaving the Windows taskbar visible.
Press F11 for true fullscreen (covering the taskbar); Esc or F11 returns
to a normal maximized window. The native maximize/restore buttons remain
available in windowed mode. The app is dark and uses
English labels, buttons, application-owned dialogs and session messages.
Windows-native file pickers may follow your system language/theme.
Engine diagnostics are displayed as emitted by the installed engine.

The Documents, Conversion settings, and Session log tabs give each panel
its own space. The settings and queue have scrollbars. Start, Cancel and
progress stay below the tabs. View log (F8) and Copy log are in the title
row; Copy log copies the current in-memory session log, even while
conversion is running. No persistent log or history is created.

If Windows Script Host is disabled by your organization, use the existing
environment's pythonw.exe to open launch.pyw (e.g. via Win+R):
    "C:\Marker\.venv\Scripts\pythonw.exe" "C:\path\to\Foliomark-v5.9\launch.pyw"
Replace the paths with yours. If Windows asks which app to use, choose the
existing environment's pythonw.exe, not a new Python installation.
The launcher selects .venv beside the app, then C:\Marker\.venv,
then pyw -3. Startup failures are shown in a dialog.

DEPENDENCIES
No new dependencies are required if 5.7 worked. Native DOCX and EPUB use
Python's standard library only (plus Tkinter for the GUI). Word, LibreOffice,
WeasyPrint, python-docx, Marker and OCR are NOT required by native DOCX.
EXTERNAL OCR ENGINE: install Tesseract OCR for the Tesseract-first
workflow. Use the Windows installer linked by the Tesseract
documentation (UB Mannheim):
    https://tesseract-ocr.github.io/tessdoc/Installation
    https://github.com/UB-Mannheim/tesseract/wiki
Keep the recommended installation folder (normally
    C:\Program Files\Tesseract-OCR\tesseract.exe).
Install your required OCR languages: English (eng), Portuguese (por),
French (fra), German (deu), Latin (lat), etc. In the app, select
tesseract.exe if not auto-detected. Under Conversion settings, the
default OCR languages setting is Auto. It detects installed Tesseract
recognition models with --list-langs and loads them together for the
same image (for example eng+por+fra). Auto excludes orientation/equation
models and does not mix broad script models with language-specific
ones when those exist. It is not automatic language identification,
and cannot recognize languages whose models are missing.
Choose… opens a multi-select list of installed models; use Auto or
select any number, or type model codes such as eng+por+fra directly.
If a model is missing, the app warns before conversion. Explicit
language order is preserved when typed manually. More models can
increase processing time and sometimes reduce OCR accuracy. Select
only relevant models if Auto loads too many. Add languages with the
Tesseract installer or authorized language data; the app never downloads
them. The log and YAML record the actual list used.
The app directly invokes the local executable, without pytesseract,
Torch, Paddle, extra Python packages, network calls or a new environment.
Tesseract is not included in this ZIP. It is a separate external dependency.
If it is absent, the app asks whether to continue with the old
Marker-only selective OCR (when available).
For PDF conversion, the GUI's Python must have pymupdf installed. Continue to use your
existing Marker executable (marker_single.exe). If needed, Browse for
the executable in the Marker environment's Scripts folder.
PyMuPDF4LLM uses the separate .pdf-venv next to the app if present,
then %LOCALAPPDATA%\pdf_para_md\Scripts\python.exe (Claude's converter),
then the GUI's console Python. Do not unnecessarily upgrade the
Marker environment. For a new separate PyMuPDF4LLM environment:
    py -3.14 -m venv .pdf-venv
    .\.pdf-venv\Scripts\python.exe -m pip install "pymupdf4llm==2.3"
Optional drag-and-drop still requires tkinterdnd2 in the GUI environment.

ENGINES
Automatic (recommended): PyMuPDF4LLM for PDFs with the Tesseract-first
OCR workflow below; native EPUB for EPUB2/3; native DOCX for .docx;
Marker for remaining supported types (e.g. XLSX, PPTX, HTML, images).
PyMuPDF4LLM: the main engine; v5.2 adds structural diagnosis before
conversion. Only a clearly affected physical page can be routed to the
page-local geometry renderer. Other pages use the existing PyMuPDF4LLM
conversion as before.

NEW IN 5.9: NATIVE DOCX - NO OFFICE INSTALLATION REQUIRED
- Automatic mode routes .docx to the built-in Open XML parser. Select
  DOCX - native to limit a batch to DOCX files. Marker and WeasyPrint
  are not called. Other engines remain unchanged.
- Editable text, headings, common run styles, lists, links, tables with
  supported merges, footnotes/endnotes linked by source ID, core metadata,
  optional section-level headers/footers and embedded raster images.
  Native styles and tables use inline HTML where appropriate.
- If the main story contains w:lastRenderedPageBreak, retain each stored
  boundary, including in paragraphs or table cells. Output labels say
  "DOCX saved page segment"; these ordinals count stored boundaries,
  NOT verified physical/editorial page numbers. Saved boundaries may
  be missing, stale or incomplete. Cached page statistics and section
  numbering starts/formats are retained only as unverified metadata
  or declarations, not converted into printed folios.
- Without saved boundaries, use section, paragraph and table locators.
  Explicit manual page breaks are not counted as saved pages.
  The PDF numbering selector applies to PDFs, not native documents.
  For verified citation pagination, export an authoritative PDF first.
- Footnote and endnote source IDs may differ from displayed note numbers.
  Current tracked-change text is retained; deletions, moved-from text
  and review comments are not converted. Complex list numbering,
  equations, shapes, fields and unsupported embedded parts may need
  review. No external linked resources are fetched or fields executed.
- Legacy .doc must first be saved as .docx in a compatible editor.
  XLSX/PPTX still use Marker. Explicit Marker mode remains available;
  missing WeasyPrint DLLs give a hint to choose Automatic/native DOCX.
- test_docx.py validates automatic native routing, saved/explicit breaks,
  structural locators, styles, notes, merged tables, metadata, image
  publishing, cancellation, and malformed or unsafe packages.

NEW IN 5.7: FOLIOMARK - CITATION-FIRST RELIABILITY
- New application identity, version and slogan. Existing engines and
  environments remain unchanged. Academic remains the default profile.
- Safe publication: the destination filename and image asset folder are
  checked again AFTER conversion. A late collision automatically receives
  a numbered alternative name without overwriting anything or rerunning
  the conversion. If a different publication error occurs, the completed
  Markdown and its assets are retained in the .foliomark-temp-* folder
  inside the chosen destination. The session log identifies its exact path.
  Click Recover save… and select foliomark-recovery.json from that folder;
  choose an accessible destination. Only saving is repeated. The preserved
  folder remains until you verify the result and delete it manually.
  Normally successful and cancelled jobs leave no temporary folders and
  there is no conversion history. Recovery applies to finished output whose
  publication failed, not an interrupted or failed extraction.
- Roman editorial folios: strict canonical Roman numerals, including
  isolated margins and detached labels alongside a running header. Nearby
  independent readings must agree for attached labels; missing labels are
  inferred only within a short corroborated sequence and clearly labeled.
  Unconfirmed isolated numbers are distinguished from direct readings.
  No unverified number is invented from PDF metadata or chapter headings.
  Manual section anchors also accept Roman numbers (e.g. 10:viii; 35:1).
- Genuine opening headings are protected from repeated-header removal
  using position, typography and separation from the body text. Strongly
  supported missing opening titles can be restored verbatim from the
  source, never substituted by a guessed title. Uncertain headings and
  corrupted OCR text still require review.
- Explicit bibliographic lists with a stable, physically aligned trailing
  year column are kept row by row instead of split into unrelated columns.
  Title and publication details remain together; only a clearly aligned
  year goes in its own cell. Ambiguous and continuation rows retain the
  source text without guessed year associations. This conservative renderer
  prioritizes reference integrity over exact typography. It does not
  reconstruct arbitrary or difficult tables; review such pages.
- No Docling, MarkItDown, or other conversion engine has been added.

NEW IN 5.6: ACADEMIC PROFILE AND NATIVE EPUB
- Academic is the default: prioritize correct source/page correspondence.
  Keep existing text, styles and geometry-based structural validation;
  skip lexical OCR replacements and independent scan audits. Tesseract
  and, if needed, Marker still recover empty/very short text layers.
  Suspected source glyph errors are reported rather than rewritten by OCR.
  Uncertain editorial folios use the precision OCR strategy with existing
  provenance/conflict guards. More recognition is not proof of pagination.
  Select Balanced or Precision when textual OCR correction is desired.
- EPUB uses an offline, standard-library parser; no new installations.
  It reads the OPF spine in declared reading order and retains linked
  notes, internal anchors, semantic formatting and optional YAML metadata.
  EPUB3 page-list and pagebreak landmarks and EPUB2 NCX pageList are
  preserved at their actual positions, including within paragraphs.
  Page labels are the book's own labels, not guaranteed print pagination;
  pageBreakSource and other declared edition metadata are preserved.
  Conflicts/unresolved labels are reported; when no static page map
  exists, section/file/anchor locators are provided, never invented pages.
  The PDF numbering selector does not determine EPUB page labels.
  Images can be omitted or saved as linked assets. Semantic styles and
  common inline CSS are supported; external/class-based CSS and fixed
  layout visual reconstruction are not fully supported. Encrypted XHTML
  cannot be parsed; DRM is not bypassed. Image-only EPUBs may require a
  different workflow. Since 5.9 DOCX has its own native parser; Excel
  still uses Marker.
- All Markdown files are published into the chosen output folder using
  the original source base name (with collision-safe suffixes if needed).
  PDF, EPUB and DOCX can be queued together in Automatic mode.

NEW IN 5.5: SELECTIVE TWO-ENGINE CONSENSUS
- Balanced enables independent Marker confirmation again, after the
  5.4 comparison showed useful lexical corrections had been missed.
- Original 300-DPI Tesseract audit lines with a unique source anchor and
  high-confidence lexical differences can be reused directly as evidence.
  Weak, ambiguous or lower-resolution probe evidence needs a new crop.
  If Marker finds a different plausible reading, a bounded local
  Tesseract reread can corroborate it without restarting Marker.
- Marker receives a single mixed consensus batch of at most 24
  independently cropped line images in Balanced (18 in Precision),
  plus up to six source-page images for eligible, unmatched legacy
  lexical checks. Targeted fallback and folio OCR are separate phases
  when they depend on prior decisions. Max 12 extra local Tesseract
  reads in Balanced, 32 in Precision. Names and references receive a
  small ranking boost, not a relaxed agreement threshold.
- In Balanced, if at least two original high-risk pages exhibit at least
  three credible anchored lexical discrepancies in total, and Marker is
  available, examine up to four nearby previously skipped scan pages at
  220 DPI. The follow-up is not recursive. A probe is only a locator;
  fresh contextual Tesseract and Marker agreement are required before
  lexical replacement. Native pages and clean documents with no risk
  signal still avoid independent OCR. Logs/YAML separate full audits,
  follow-up probes, skipped scans, reused first reads and Marker batches.
- Protect source word boundaries: pure same-letter joins such as
  "If a" -> "Ifa" are never applied merely because OCR engines agree.
  Uncertain joins remain review-only; source-confirmed hyphen restoration
  continues to work independently. This conservative guard can leave
  some genuine source segmentation errors uncorrected.
- For an inferred folio bracketed by independently read neighbors, try
  300-DPI line recognition in Balanced first, then 450 DPI only if no
  digits were read. If supported without disagreement, corroborate the
  sequence without invoking Marker.

PERFORMANCE PROFILES (from 5.4, updated)
- Academic (default): existing PDF text + source/page validation; no lexical
  OCR or scan audit. Missing text and uncertain folios may use OCR.
- Balanced: targeted Tesseract, plus independent full-page OCR
  only for scanned pages with structural recovery, a suspicious OCR
  target, low source correspondence or visibly anomalous source glyphs.
  Adds bounded follow-up probes if recurrent risk is detected, and
  independent Marker confirmation of anchored lexical differences.
  Marker fallback can also repair unresolved targeted regions.
- Fast: targeted Tesseract, including genuinely missing text layers;
  no full-page audit of existing scan layers and no Marker PDF fallback.
  An isolated single-resolution folio read can corroborate an already
  bracketed inferred number; other uncertain folios remain unresolved.
- Precision: audits all detected scanned text layers and uses the
  previous contextual crop and Marker consensus logic. Multiple
  Tesseract resolutions for uncertain folios.
- Custom: changing any audit/fallback/consensus checkbox selects Custom.
  When scan audit is enabled, all detected scans are audited; multiple
  folio reads are available. These profiles are distinct from the
  whole-document Marker engine's own mode setting.
- The PDF preflight shares its geometry and structural diagnosis with
  cross-validation and OCR planning inside the interface process.
  The independently installed PyMuPDF4LLM converter still runs its
  own page geometry analysis, preserving environment isolation.
- Uncertain folio Marker calls are grouped in raster-only batches of up
  to 18; conflicting digits never overwrite established folios.
  Target and folio batches remain separate from the combined line/legacy
  consensus batch where later decisions depend on earlier recognition.
- Session log reports elapsed time per document and batch, stages and
  subprocess counts for Tesseract and Marker. Child OCR time is included
  in its parent OCR stage, so do not sum both. No persistent history.
- Skipped scan audit does NOT mean verified accuracy. Subtle OCR errors
  without a detectable signal may remain. Use Precision for old, critical
  or badly damaged scans. No change to flat Markdown publication.

CHANGES FROM 5.3
- All Markdown files go directly to the one selected destination folder.
  For example: Berlim.md, Hislop.md, Hislop Original.md.
  Same-name files never overwrite existing results: Hislop (2).md, etc.
  If images are extracted and referenced, only those resources go into
  a companion folder such as Hislop_assets; otherwise no subfolder,
  metadata JSON or intermediate file is published. Double-click a
  completed queue row to open its Markdown file.
- Contextual OCR: align uncertain words to source-page line coordinates,
  read the original line crop with Tesseract at higher resolution, then
  independently read its raster-only crop with Marker. This can handle
  short illustration-list lines and names repeated at distinct positions.
- Restore a compound hyphen at a source line break only when the same
  intact compound is present elsewhere in the document and the local
  source alignment is strong. Ambiguous hyphens remain review items.
- Contents cleanup: discard narrowly recognized isolated dot-leader
  debris, retain actual entries. An isolated running head on a scanned
  two-column excerpt can be excluded when headers are disabled.
- Folio sequence: if an inferred page is bracketed by directly read
  consecutive editorial numbers and an isolated OCR read supports it
  without conflicting digits, record it as sequence corroborated by OCR,
  distinct from a directly confirmed folio. Never assume missing numbers.

STRUCTURAL PREFLIGHT (from 5.2)
- Overlapping OCR layers: detects many near-identical lines located at
  the same physical coordinates in a scan. Preserves one source reading
  and logs alternate readings for review. Text repeated at genuinely
  different locations is not deleted.
- Two columns: independent source-line geometry plus a visual raster gap
  check. A spanning title or a thin center rule no longer blocks recovery.
  On affected scanned pages, ordered source spans are rendered directly
  to Markdown, instead of sending a corrupted layout back to PyMuPDF4LLM.
- Numbered illustration lists: separate items and preserve wrapped lines.
- Contents: recognizes a centered contents title and dense dot leaders
  with right-aligned page numbers. Produces a two-column Markdown table;
  uncertain fragments/non-numeric entries are retained, not invented.
- Physical page mapping: the local converter builds an explicit marker
  for every source page; low lexical correspondence warns instead of
  suppressing independently known folios across a whole file. Marker
  whole-document output still uses the stricter correspondence guard.
- OCR headings: the cropped heading is matched to the deduplicated
  source line, not to text from both overlapping OCR layers.
- Folio OCR: tries isolated uncertain printed numbers (including an ink
  cluster at the center of a blank bottom margin) at 300, 450 and 600 DPI.
  Conflicting/low-confidence reads remain review items. A second OCR
  engine can corroborate a candidate when Marker fallback is enabled.
  Existing sequence-derived page numbers are not overwritten by a
  conflicting OCR result. The YAML records candidates and their origin.
- Manual numbering: 1:48; 2:- means physical page 1 is editorial 48,
  then resume automatic detection from physical page 2. Useful when
  an excerpt is followed by unnumbered front matter or unrelated pages.

These structural rules are deliberately conservative. Complex mixed
layouts, raster-only typography, TOC imperfections and ambiguous
footers may still need human review. No extra models, Python packages,
network access or modification of the source PDF.
Marker: whole-document conversion, using your installed Marker. The
legacy whole-document engine is not split into regions. On two-column
books it can mix reading order; prefer Automatic.
PyMuPDF - columns: plain text extraction for comparison. No OCR in this
manual engine. Font evidence can restore some styles.

HYBRID OCR: TESSERACT FIRST
Enabled for Automatic and PyMuPDF4LLM. The existing extraction and
cross-validation run first. Selective OCR now routes as follows:
- Targeted regions: suspicious heading/word or short/missing text layer.
  Tesseract reads grayscale source pixels at up to 300 DPI, using the
  single-line mode for short crops. A minimum word confidence of 75
  and the existing source/Markdown anchoring rules are required.
  An overwhelmingly uppercase heading can retain its uppercase form.
  Only accepted regions are revised, and before/after details appear
  in the session log.
- Audit scanned pages (ON in Balanced and Precision): in Balanced, initially only scanned pages with
  a strong risk signal are independently audited, with bounded follow-up probes. Precision audits all
  pages having a large page image or predominantly invisible text.
  Native/mixed pages usually skip the audit. OCR line output is aligned
  to local, unique Markdown anchors regardless of OCR reading order.
  High-confidence differences are recorded for review. Pure
  word-spacing repairs or anomalous words require strong two-sided
  contextual matches and conservative guards. The existing
  Conservative repairs option controls audit automatic repairs.
  Do not interpret PDF layer agreement, confidence or anchored line
  counts as a verified character accuracy score.
- Confirm audit text with Marker (ON in Balanced and Precision; requires Marker fallback):
  contextual line candidates are bounded to 8 per structural page,
  4 per other page, with per-document limits described above. The older
  word-only consensus route remains available for eligible candidates
  not handled by contextual line refinement (up to 12 words, 6 pages),
  in the same Marker batch. A lexical correction requires exact
  independent OCR agreement, a unique contextual anchor and conservative
  style/number/accent preservation checks. Pure spacing splits can use two
  confident Tesseract readings; same-letter joins remain review-only. Uncertain differences remain in the log
  and optional YAML. Disable this switch for a Tesseract-only audit.
- Marker fallback (default ON): region crops not safely recognized by
  Tesseract may use the earlier Marker Fast crop/full-page fallback.
  No fallback requests are made for successful Tesseract targets.
- Only genuinely short/missing source layers can receive recovered
  full scan text; existing meaningful Markdown is never overwritten
  by whole-page OCR. In this exceptional case, reading order, styles,
  headers and printed page numbers require manual review.
- Uncheck Audit scanned pages for a faster targeted-only workflow;
  uncheck Selective OCR for the earlier main-engine-only workflow.
  Audit is intentionally optional because it takes additional time.
  OCR language codes must correspond to installed Tesseract data.
  Tesseract and Marker run without a persistent command prompt.
- Geometry, physical markers, and editorial page-number rules remain
  the responsibility of the main converter. Folio OCR checks uncertain
  page numbers separately and never rewrites the original PDF or user
  rules. Logs and
  temporary image/TSV/PDF files are not persisted as history.

LIMITATIONS
This is not a spelling dictionary or a language-model proofreader.
There can be correct-looking but wrong OCR results, even agreement
between two engines can be wrong, and low-confidence or unaligned
content can remain undetected. For the scanned pages, scan audit
reports possible omitted lines rather than inserting them.
If the scan has no text layer, OCR cannot guarantee native font styles
or printed page numbers; apply a manual page rule if needed.
The number of targeted regions is capped as in v4.2. Native/mixed
classification is heuristic: full-page photos/tables may trigger audit,
and tiled/mixed scans may not be recognized. No promise is made of
perfect OCR or preservation of all typographic information.
If Tesseract fails, the log explains the reason and Marker fallback is
used for eligible targets when available; the independent audit may
be skipped. Intermediate files are deleted, and the source is unchanged.
Cancellation stops active child processes.

EXISTING FEATURES RETAINED
- All options from v4: bold/italics/underline/superscript/subscript,
  conservative lexical repairs, list splitting, heading detection,
  cross-validation, possible footnote warnings, YAML, and header/footer
  choices. Font restoration and footnote detection rely on evidence
  and do not guarantee complete visual reconstruction.
- Physical, editorial, or both page markers; manual printed-page rules.
  The generated Markdown's page-marker vocabulary stays compatible
  with previous Portuguese output; the UI itself is English.
- Queue, recursive folders, parallel jobs, cancellation, unique
  destination Markdown filenames, page analysis, validation of existing Markdown.
- No installation program, database or persistent conversion history.
- User-selected images: region OCR never merges references to temporary
  crop images into the main output. Main PyMuPDF4LLM images are optional;
  keep extraction disabled for the best two-column reading order.
- Word/Excel: export the authoritative edition to PDF when real printed pagination
  is essential. Native DOCX locators and Office conversion pages are not guaranteed
  to match the physical printing layout.

SUGGESTED TEST
Use Automatic engine and Academic profile for citation-first extraction.
Select Balanced for more OCR-based text correction, with Tesseract available.
Repeat the same PDF with Fast and Precision, same OCR languages and
one parallel job. Compare session and stage timings and page markers.
For English-only tests, select eng for reproducibility. Review the log
with F8 or Copy log. Marker fallback must be available for the full
Precision comparison. The app preserves filename collision suffixes.

TESTING
Version 5.5: test_balanced exercises reuse of first-pass evidence,
one combined line/legacy Marker batch, forced probe rereads, rejected
disagreements, preserving "If a", bounded follow-up on a long scan,
and 300-DPI confirmation of bracketed folios. All previous offline
tests pass. An additional audit-only test uses actual English Tesseract
on the supplied PDFs and previous 5.4 Markdown, with simulated Marker
responses limited to already visually verified readings; no fresh
PyMuPDF4LLM conversion or live Marker executable is available here.
Results are partial evidence, not guaranteed accuracy or Windows timings.
See the session log after a local test for real performance.

Version 5.4: test_performance verifies profile routing, identical cached
and uncached analysis results, scan skipping, physical markers and two
uncertain folios confirmed in one simulated Marker batch. All previous
offline regression tests also pass. Real Tesseract tests on supplied
PDFs and previously converted Markdown compare the post-extraction
pipeline (not fresh conversion). With English OCR, no Marker, one process,
Hislop (8 pages) took approximately 1.4 s / 17.1 s / 41.0 s in Fast /
Balanced / Precision; OCR audited 0 / 4 / 8 scanned pages respectively.
These are machine-specific illustrative measurements, not full conversion
benchmarks or comparisons against Sidekick. Windows GUI, fresh
PyMuPDF4LLM conversion and live Marker still need local verification.

Version 5.3: all Python sources compiled; previous self-tests plus
test_output and test_line_refine passed. Tests cover flat publication,
filename collision handling, image references, contextual crop agreement
and disagreement, repeated local anchors, style preservation, compound
hyphens, and folio corroboration / contradiction. Using supplied PDFs
and the preceding Markdown, actual English Tesseract separately read
four suspicious illustration-list expressions and repeated proper names
in their local line crops. Lexical correction still requires live Marker
agreement; the tests simulate that independent evidence. The fresh
PyMuPDF4LLM conversion, live Marker and Windows GUI are not available
in this test environment. Some damaged folios remain inconclusive.

Version 5.2: compiled all Python sources and passed test_quality,
test_ocr, test_hybrid, test_languages and test_structure. The last test
exercises the actual conversion router with a stub for the third-party
converter on unaffected pages, plus synthetic duplicate layers,
column order, pagination, and conflicting folio recognition.

Using the user's three PDFs and previous Markdown for unaffected pages,
the new structural path and real installed Tesseract English model
were tested. No fresh PyMuPDF4LLM or Marker executable is available in
the test environment.
- Hislop (8 pages): 79 overlapping lines resolved on physical page 1;
  61 numbered illustration entries separately retained; real Tesseract
  recovered LIST OF ILLUSTRATIONS. All 8 physical markers displayed
  and editorial 48--54 retained with inferred 48 and 52 identified.
- Hislop Original (2 pages): ordered both columns correctly; previously
  6 repeated instances of one sentence now 1. In the first page audit,
  all 124 eligible OCR lines were anchored. Contents became a 43-entry
  two-column table; stray/uncertain source glyphs remain for review.
- Berlin (3 pages): no structural intervention or OCR repair; existing
  Markdown body unchanged and folios 39--41 retained.
- Folio reading for damaged 48 and 52 remained inconclusive with
  Tesseract. The program correctly did not replace them by incorrect
  candidate numerals. In the two-page excerpt, enter 1:48; 2:- if you
  have confirmed that printed 48 is correct and the next page is
  unnumbered. Marker fallback may produce additional evidence on Windows.
- All user source PDFs were unchanged. The Windows GUI, live Marker
  integration, and fresh PyMuPDF4LLM conversion require your local test.

Version 5.1: all Python files compiled; the tests below passed. Actual
Tesseract --list-langs was tested with the available English model;
multilingual model detection, selection and missing-language handling
were tested with mocked installed language lists. The Windows maximized
startup and multilingual recognition with multiple actual models remain
to be verified on Windows. OCR routing/repair algorithms are unchanged
from version 5.0.
Version 5.0: Linux test_quality, test_ocr and test_hybrid passed. The new Tesseract command-line integration was run with the
actual supplied Hislop.pdf and Berlim.pdf, starting from earlier
PyMuPDF4LLM Markdown output (not rerunning PyMuPDF4LLM here).
- Hislop (8 pages): real Tesseract recognized/recovered LIST OF
  ILLUSTRATIONS and DIONUSIACA. Independent scan audit flagged 34
  distinct lexical differences and one unanchored high-confidence line.
  With previous real Marker Markdown used as simulated second-engine
  CLI evidence, four additional word corrections were accepted, then
  individually checked against the source page images. Thirty
  lexical differences remained for review.
- Berlin (3 pages): zero edits, unchanged Markdown body, no
  high-confidence contextual differences detected under these rules.
- Both retained all physical page markers. Source files were unchanged.
The actual new Marker executable, fresh PyMuPDF4LLM conversion, and
Windows GUI have not been tested here. The prior Marker output was
used as simulated evidence, so the live Marker results can differ.
No user PDFs or prior Markdown are bundled in this ZIP.

Optional local self-tests (pymupdf required):
    python test_quality.py
    python test_ocr.py
    python test_hybrid.py
    python test_structure.py
    python test_languages.py
    python test_output.py
    python test_line_refine.py
    python test_performance.py
    python test_balanced.py
These tests use temporary synthetic documents and mock OCR evidence.

Version 5.7: test_v57 exercises Roman text-layer folios, mixed Roman/Arabic
manual sections, protected opening titles, row-aligned publication details,
late destination collisions and actual worker recovery after a simulated
publication failure. The tests use synthetic PDFs and stub the separately
installed PyMuPDF4LLM model where needed.
