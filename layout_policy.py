"""Conservative selection of PyMuPDF's own layout path, not a new engine."""
from collections import Counter
from difflib import SequenceMatcher
import re
import statistics
from quality_tools import md_tokens, seq

MODES = {"Adaptive": "adaptive", "Geometry (fast)": "geometry", "Full (neural)": "full"}
MODE_HELP = {
    "Adaptive": "Use geometry for clear single-column prose; use neural layout for complex pages and retry weak text correspondence.",
    "Geometry (fast)": "Disable neural layout for the entire PDF. Benchmark option; inspect complex layouts carefully.",
    "Full (neural)": "Use the previous neural-layout path for every page sent to PyMuPDF4LLM.",
}


def normalize_mode(mode):
    if mode in MODES:
        return MODES[mode]
    if mode in MODES.values():
        return mode
    raise ValueError("Unknown PDF layout mode: " + str(mode))


def layout_switch():
    """Prefer the documented integrated 2.x switch; support older wrappers."""
    import pymupdf
    switch = getattr(pymupdf, "use_layout", None)
    if callable(switch):
        return switch
    try:
        import pymupdf4llm
        switch = getattr(pymupdf4llm, "use_layout", None)
        if callable(switch):
            return switch
    except ImportError:
        pass
    return None


def choose_layout(page, geometry, plan, excluded, gutter, no_images):
    """Only a demonstrably ordinary prose page goes down the fast route.

    A missed table or complex layout must not be traded for performance.
    Sparse/rotated pages, scans, graphics, columns, and unusual alignment
    stay with the full converter. Existing native structural repairs are
    handled before this function.
    """
    import pymupdf
    if not no_images:
        return "full", "image extraction requested"
    if page.rotation:
        return "full", "rotated page"
    if gutter is not None or plan.gutter is not None:
        return "full", "possible columns"
    if plan.scan or plan.reason or plan.ambiguous:
        return "full", "scan or structural uncertainty"
    lines = [line for i, line in enumerate(geometry.linhas) if i not in excluded and line]
    if len(lines) < 7 or sum(len(line) for line in lines) < 65:
        return "full", "sparse or title page"
    width = max(1, page.rect.width)
    area = max(1, page.rect.get_area())
    try:
        for image in page.get_image_info():
            rect = pymupdf.Rect(image["bbox"]) & page.rect
            if rect.get_area() / area > .012 or rect.width > width * .20:
                return "full", "visible illustration"
        drawings = page.get_drawings()
        # Exclude tiny decoration; meaningful drawn rules, boxes, or paths
        # can carry tables, graphs, equations, or underlining.
        for drawing in drawings:
            rect = pymupdf.Rect(drawing["rect"])
            if rect.width >= width * .12 or rect.height >= page.rect.height * .08:
                return "full", "vector rules or graphics"
        if len(drawings) >= 4:
            return "full", "multiple vector elements"
    except Exception:
        return "full", "geometry inspection unavailable"

    # A true table often repeats large internal gaps between cell text.
    # Use a cautious repeated-row signal rather than the white-space gap
    # of a single indented line.
    gapped = 0
    for line in lines:
        if any(b[0] - a[2] >= max(18, width * .035)
               for a, b in zip(line, line[1:])):
            gapped += 1
    if gapped >= 2:
        return "full", "possible aligned cells or columns"
    long_lines = [line for line in lines if len(line) >= 5 and
                  line[-1][2] - line[0][0] >= width * .28]
    if len(long_lines) < max(5, .55 * len(lines)):
        return "full", "irregular text blocks"
    left = statistics.median(line[0][0] for line in long_lines)
    aligned = sum(abs(line[0][0] - left) <= width * .055 for line in long_lines)
    if aligned / len(long_lines) < .82:
        return "full", "multiple left alignments"
    # A dense cluster of tiny footnotes can be kept on the full path.
    sizes = [ln.size for ln in plan.lines if ln.size > 0 and len(ln.text.split()) >= 4]
    if sizes:
        typical = statistics.median(sizes)
        if sum(x < typical * .73 for x in sizes) >= 3:
            return "full", "small-font notes"
    return "geometry", "regular single-column prose"


def _tokens(text):
    # Use the same Markdown-visible tokenization as the existing audit.
    # A line-break hyphen may be rejoined by a converter; this tolerant
    # comparison is a routing signal, not a claim of exact transcription.
    text = re.sub(r"(?<=\w)-\s*\n\s*(?=\w)", "", text)
    return seq(md_tokens(text))


def correspondence(source, markdown):
    """Estimate coverage/order and missing numeric tokens on one clean page."""
    expected, got = _tokens(source), _tokens(markdown)
    if not expected:
        return 1.0, 1.0, 0
    a, b = Counter(expected), Counter(got)
    overlap = sum((a & b).values()) / max(len(expected), len(got), 1)
    order = SequenceMatcher(None, expected, got, autojunk=True).ratio()
    digits = lambda token: any(c.isdecimal() for c in token)
    missing_numbers = sum(max(0, count - b[token]) for token, count in a.items() if digits(token))
    return overlap, order, missing_numbers


def needs_retry(score):
    overlap, order, missing_numbers = score
    return overlap < .965 or order < .94 or missing_numbers > 0


def prefer_retry(old, new):
    """Never replace the first candidate just because neural layout ran.
    
    Avoid sacrificing numeric tokens for a small gain elsewhere.
    """
    if new[2] > old[2]:
        return False
    # Preserve the best lexical coverage/order, with a slight tolerance
    # for an order tradeoff when a missing numeric token is recovered.
    if new[2] < old[2] and new[0] >= old[0] - .015 and new[1] >= old[1] - .025:
        return True
    return new[0] >= old[0] - .005 and new[1] >= old[1] - .005 and (
        new[0] + new[1] > old[0] + old[1] + .005
    )
