"""Balanced 5.5: one batch, reuse, bounded probes, word-boundary safety."""
from pathlib import Path
from tempfile import TemporaryDirectory
from collections import defaultdict
from unittest.mock import patch
import pymupdf
from line_refine import Candidate, differences, text_reading, anchor, safe_edit, refine
from structure_tools import source_lines
from hybrid_ocr import hybrid_assist
from performance import policy
from test_hybrid import tsv,marker
from pdf_tools import inspect_pdf
from folio_ocr import review_folios

def run():
    old="He said If a man read Baithuiia in the ancient records."
    wrong="He said Ifa man read Baithulia in the ancient records."
    second="The author wrote these lines about MALLEI within his printed notes."
    fixed=second.replace("MALLEI","MALLET")
    assert policy("Balanced",{})["ocr_consensus"]
    ds=differences(old,text_reading(wrong))
    assert len(ds)==2 and any(d.spacing for d in ds)
    join=next(d for d in ds if d.spacing)
    assert safe_edit(old,anchor(old,old),join) is None
    with TemporaryDirectory() as td:
        root=Path(td)
        with pymupdf.open() as doc:
            p=doc.new_page(width=600,height=800)
            p.insert_text((35,80),old,fontsize=11)
            p.insert_text((35,100),second,fontsize=11)
            box=source_lines(p)[0].box
            candidate=Candidate(0,box,old,text_reading(wrong),ds,12)
            body=[old+"\n\n"+second];calls=[]
            def no_light(*args):raise AssertionError("high-confidence first read should be reused")
            def mixed_marker(pdf,out):
                calls.append(pdf)
                with pymupdf.open(pdf) as cropped:
                    assert len(cropped)==2 and all(not page.get_text().strip() for page in cropped)
                    assert cropped[0].rect.height<100 and cropped[1].rect.height>600
                return marker(0)+wrong+"\n\n"+marker(1)+old+"\n\n"+fixed
            r,changes,reviews,handled=refine(doc,body,[candidate],no_light,mixed_marker,root,print,
                strategy="balanced",legacy_candidates={0:[("MALLEI","MALLET")]})
            assert body==[old.replace("Baithuiia","Baithulia")+"\n\n"+fixed],body
            assert r["accepted_consensus"]==1 and r["accepted_legacy"]==1
            assert r["tesseract_line_reads"]==0 and r["reused_full_page_reads"]==1 and r["marker_batches"]==1 and len(calls)==1
            assert ("If a","Ifa") in reviews[0]
            # A low-resolution probe must obtain fresh local Tesseract evidence.
            sub=root/"probe";sub.mkdir();candidate.probe=True;body=[old]
            c=[]
            def light(image,out,psm,dpi):c.append(psm);return tsv(wrong)
            r,changes,reviews,handled=refine(doc,body,[candidate],light,lambda *args:marker(0)+wrong,sub,print,strategy="balanced")
            assert c==[7] and r["reused_full_page_reads"]==0 and body==[old.replace("Baithuiia","Baithulia")]
            # Disagreement protects against lexical changes and word joins.
            sub=root/"disagree";sub.mkdir();candidate.probe=False;body=[old]
            r,changes,reviews,handled=refine(doc,body,[candidate],no_light,lambda *args:marker(0)+old,sub,print,strategy="balanced")
            assert not changes and body==[old]
        # A bounded follow-up never recursively escalates to all scans.
        pfile=root/"pages.pdf"
        with pymupdf.open() as doc:
            for _ in range(7):
                p=doc.new_page();p.insert_text((35,80),old,fontsize=11)
            doc.save(pfile)
        base="".join(marker(i)+old+"\n\n" for i in range(7))
        calls=[]
        def light(image,out,psm,dpi):calls.append(dpi);return tsv(wrong)
        def found(page,*a,**kw):
            box=source_lines(page)[0].box
            return [Candidate(page.number,box,old,text_reading(wrong),ds,12,kw.get("probe",False))]*2
        opts=policy("Balanced",dict(structural_pages=[1,2],autofix=True))
        with patch("hybrid_ocr.page_profile",return_value=("scan/text layer",1,1)),patch("hybrid_ocr.plan_regions",return_value=([],[])),patch("line_refine.discover",side_effect=found),patch("line_refine.refine",return_value=({"accepted_spacing":0,"accepted_consensus":0,"accepted_legacy":0,"legacy_pages":0},[],{},{})):
            out,r,issues=hybrid_assist(pfile,base,opts,light,lambda *a:"",print)
        assert r["audit_pages"]==2 and r["probe_pages"]==2 and r["audit_skipped_scans"]==3, r
        assert r["probe_physical_pages"]==[3,4] and calls==[300,300,220,220],calls
        # Favor 300 DPI for a bracketed missing folio and avoid Marker.
        f=root/"folio.pdf"
        with pymupdf.open() as doc:
            for label in ("51","Is","53"):
                p=doc.new_page(width=600,height=800);p.insert_text((295,780),label,fontsize=10)
            doc.save(f)
        info=inspect_pdf(f);info.printed=[("51","lido"),("52","deduzido"),("53","lido")]
        c=[]
        def folio_light(image,out,psm,dpi):c.append((psm,dpi));return tsv("52",88)
        def no_marker(*args):raise AssertionError("bracketed folio does not need Marker")
        report,issues=review_folios(f,info,{},folio_light,no_marker,print,mode="balanced")
        assert info.printed[1]==("52","ocr_sequencia") and c==[(7,300)] and report["marker_batches"]==0
    print("OK: single mixed consensus batch, reused evidence, probe reread, protected word boundaries, bounded follow-up, bracketed folio.")
if __name__=="__main__":run()
