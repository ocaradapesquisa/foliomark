"""Explicit performance policies. OCR risk is a routing heuristic, not accuracy."""
from contextlib import contextmanager
from time import perf_counter

PROFILES = {
    "Academic": dict(ocr_audit=False, marker_fallback=True, ocr_consensus=False, audit_scope="none", folio_mode="academic", lexical_ocr=False),
    "Fast": dict(ocr_audit=False, marker_fallback=False, ocr_consensus=False, audit_scope="none", folio_mode="fast"),
    "Balanced": dict(ocr_audit=True, marker_fallback=True, ocr_consensus=True, audit_scope="risky", folio_mode="balanced"),
    "Precision": dict(ocr_audit=True, marker_fallback=True, ocr_consensus=True, audit_scope="all", folio_mode="precision"),
}
DESCRIPTIONS = {
    "Academic": "Citation-first: preserve source text, recover missing text and check editorial folios; no lexical OCR rewriting.",
    "Fast": "Targeted Tesseract only. No independent scan audit or Marker fallback for PDFs.",
    "Balanced": "Risk-based scan audit, limited follow-up probes, and one batched Marker consensus check.",
    "Precision": "Audit all detected scans, contextual consensus and multiple folio reads.",
    "Custom": "Use your chosen OCR switches; audit all detected scans when enabled.",
}

def policy(profile, options):
    """Preset policy is independent of the main Marker engine mode."""
    result=dict(options)
    result["lexical_ocr"]=True
    if profile in PROFILES:result.update(PROFILES[profile])
    else:result.update(audit_scope="all",folio_mode="precision")
    if not result.get("ocr_audit",True):result["audit_scope"]="none"
    if not result.get("marker_fallback",True):result["ocr_consensus"]=False
    result["performance_profile"]=profile
    return result

def audit_risk(i, source_text, structural_pages, target_pages, failed_pages):
    """One strong source anomaly, a structural issue or failed alignment
    justifies auditing a scanned page. Not a language or spelling check."""
    if i+1 in structural_pages:return "structural recovery"
    if i in target_pages:return "suspicious OCR target"
    if i+1 in failed_pages:return "low source correspondence"
    from ocr_assist import anomalies
    if anomalies(source_text):return "visibly anomalous text-layer characters"
    return ""

class Timings:
    def __init__(self):
        self.start=perf_counter()
        self.seconds={}
        self.counts={}
    @contextmanager
    def measure(self,name):
        start=perf_counter()
        self.counts[name]=self.counts.get(name,0)+1
        try:yield
        finally:self.seconds[name]=self.seconds.get(name,0.0)+perf_counter()-start
    def summary(self):
        return ", ".join(f"{name}: {seconds:.2f}s ({self.counts[name]}×)" for name,seconds in self.seconds.items())
    def total(self):
        return perf_counter()-self.start
