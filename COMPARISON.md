# Comparison: Foliomark, Markdown Sidekick and Markitdown

Differences observed when converting the same three files (two PDFs and one EPUB) to Markdown on December 26, 2026.

**Legend:** ✅ yes · ⚠️ partly · ❌ no

## Summary

| Feature | Foliomark | Markdown Sidekick | Markitdown | Why it matters |
|---|:---:|:---:|:---:|---|
| Text from a digital PDF | ✅ | ✅ | ❌ | Words run together are hard to read and search |
| Text from a scanned PDF with OCR | ✅ | ⚠️ | ✅ | Missing passages are easy to overlook |
| Text from an EPUB | ✅ | ✅ | ✅ | All three preserve the content |
| Rebuilt paragraphs (PDF) | ✅ | ✅ | ❌ | Avoids broken lines and hyphenated words |
| Tables (PDF) | ⚠️ | ⚠️ | ❌ | Numbers lose their meaning without columns |
| Headings in PDFs | ⚠️ | ⚠️ | ❌ | Make the text easier to navigate and split |
| Headings in EPUBs | ❌ | ❌ | ❌ | Chapter titles come out as plain text |
| Running headers and footers removed (PDF) | ⚠️ | ⚠️ | ❌ | Avoids interruptions in the middle of sentences |
| PDF page markers | ✅ | ⚠️ | ❌ | Let you trace text back to the original |
| Printed page numbers | ⚠️ | ❌ | ❌ | These are the numbers used in citations |
| Superscript note markers (PDF) | ✅ | ❌ | ❌ | Separate note numbers from the text |
| Internal EPUB links | ✅ | ❌ | ❌ | Connect markers to notes and contents to chapters |
| References to PDF figures | ❌ | ✅ | ❌ | Show where a chart or diagram appeared |
| Italics from the EPUB | ❌ | ❌ | ❌ | Mark titles of works and emphasis |
| Clean Markdown | ⚠️ | ✅ | ⚠️ | Makes editing and review easier |

## Measured results

| Measure | Foliomark | Markdown Sidekick | Markitdown |
|---|---:|---:|---:|
| Words recovered: digital PDF article | **99.8%** | 98.6% | 64.1% |
| Words recovered: scanned book with OCR | 98.8% | 91.8% | **99.6%** |
| Words recovered: EPUB book | 99.99% | 99.99% | 99.99% |
| Usable tables in the article | **5 of 6** | 2 of 6 | 0 of 6 |
| Headings marked: article / scanned / EPUB | **9 / 11 / 0** | 8 / 0 / 0 | 0 / 0 / 0 |
| PDF pages marked: article / scanned | **22 of 22 / 34 of 34** | 22 of 22 / 33 of 34 | 0 / 0 |
| Working internal EPUB links | **360 of 360** | 0 of 360 | 0 of 360 |
| Figures referenced in the article | 0 of 3 | **3 of 3** | 0 of 3 |

## Differences explained

| Program | Strengths | Limitations observed | Best for |
|---|---|---|---|
| **Foliomark** | Best overall handling of text, tables, notes and page numbers; working EPUB links | Two wrong printed page numbers in the scanned book; one rotated table duplicated and truncated; article title not marked as a heading; figures omitted; excess bold and HTML | Research, note-taking and citation, with page numbers checked |
| **Markdown Sidekick** | Clean Markdown; well-rebuilt paragraphs; figures referenced | Four of six tables broken apart, one with reversed letters; part of the scanned table of contents lost; note numbers attached to the text | Reading and AI use, for texts without important tables |
| **Markitdown** | Highest word recovery in the scanned book; good EPUB text | Words run together in the article; broken lines; headers in the middle of the text; paragraphs turned into false tables; no headings or page markers | EPUBs, when note links are not needed |

## How the test was done

| File | Type | Length |
|---|---|---|
| Jeffery-Schwikkard, *Religious citizens, secular states* (2024) | Digital PDF with tables and figures | 22 pages |
| Lecky, *History of European Morals* (1869), excerpt | Scanned PDF with an OCR layer | 34 pages |
| Herman, *The Cave and the Light* (2013) | EPUB | about 240,000 words |

- **Words recovered:** the percentage of words in the original that appear intact in the Markdown, excluding markup. Words run together count as lost. For the PDFs, running headers and footers were removed from the reference text.
- **Scanned book:** the reference is the OCR text already in the PDF. The percentage does not measure that OCR's errors against the printed page.
- **Tables:** assessed by reading. "Usable" means that rows and columns still correspond, even with minor formatting flaws.
- **Underlying converters:** according to the files' metadata, Foliomark 5.7 used PyMuPDF4LLM for the PDFs and its own converter for the EPUB; Markdown Sidekick used `pdflayout` for the PDFs and `markitdown` for the EPUB. The files do not state the versions of Markdown Sidekick or Markitdown.

## Limitations

The test used three files and a single configuration of each program. The results describe these cases and may differ with other documents, versions or settings.
