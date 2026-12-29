# Third-party components

This packaging configuration retains existing Foliomark conversion engines.
It does not import Sidekick code or add a new conversion engine.

- CPython and Tk/Tcl: https://www.python.org/
- PyMuPDF (including the integrated Markdown API): https://pymupdf.readthedocs.io/
- PyInstaller: https://pyinstaller.org/
- tkinterdnd2: https://pypi.org/project/tkinterdnd2/
- Tesseract OCR: https://github.com/tesseract-ocr/tesseract
- Compact language data: https://github.com/tesseract-ocr/tessdata_fast/tree/4.1.0
- Optional external Marker: https://github.com/datalab-to/marker

The build collects available dependency license/notice files into licenses/
and includes the Tesseract distribution notices and language-data license.
build-dependencies.txt records the resolved Python dependencies.

This list is a starting point, not a license compliance certification.
Before publishing the binary, review PyMuPDF's AGPL/commercial licensing,
the other redistributed components and their source/notice requirements;
provide the applicable corresponding sources/offer and project license.
Foliomark's own license must be supplied by the maintainer; this update
does not select or change that license.
