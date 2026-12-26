"""Profile, shared preflight, selective scan and batched folio regression."""
import tempfile
from pathlib import Path
from unittest.mock import patch
import pymupdf
from performance import policy,Timings
from pdf_tools import inspect_pdf,MARKERS
from quality_tools import audit_document
from ocr_assist import plan_regions
from hybrid_ocr import hybrid_assist
from folio_ocr import review_folios
from test_hybrid import tsv,marker

def run():
    assert policy("Fast",{})["marker_fallback"] is False
    assert policy("Balanced",{})["audit_scope"]=="risky"
    assert policy("Precision",{})["ocr_consensus"]
    assert policy("Custom",{"ocr_audit":False})["audit_scope"]=="none"
    assert not policy("Custom",{"marker_fallback":False,"ocr_consensus":True})["ocr_consensus"]
    with tempfile.TemporaryDirectory() as td:
        root=Path(td);src=root/"source.pdf"
        good="We carefully read this original page and preserve every printed word."
        bad="We carefully read the abc1def token and preserve every printed word."
        with pymupdf.open() as doc:
            for i,text in enumerate((good,good,bad)):
                page=doc.new_page()
                if i:
                    with pymupdf.open() as raster:
                        p=raster.new_page();p.insert_text((30,80),text,fontsize=10)
                        page.insert_image(page.rect,pixmap=p.get_pixmap())
                    page.insert_text((30,80),text,fontsize=10,render_mode=3)
                else:page.insert_text((30,80),text,fontsize=10)
            doc.save(src)
        original=src.read_bytes()
        base=marker(0)+good+"\n\n"+marker(1)+good+"\n\n"+marker(2)+bad
        opts=dict(engine="PyMuPDF4LLM",autofix=True)
        info=inspect_pdf(src,keep_analysis=True)
        assert info.analysis_cache is not None
        cached=dict(opts,_analysis_cache=info.analysis_cache,_source_texts=info.texts,structural_pages=[],_risk_pages=set())
        x,w=audit_document(src,base,opts,lambda x:None)
        with patch("layout_tools.analyze_layout",side_effect=AssertionError("unexpected re-analysis")),patch("structure_tools.analyze",side_effect=AssertionError("unexpected structural re-analysis")):
            y,w2=audit_document(src,base,cached,lambda x:None)
        assert (x,w)==(y,w2)
        with pymupdf.open(src) as doc:
            uncached=plan_regions(doc,opts)
            with patch("ocr_assist.analyze_layout",side_effect=AssertionError("unexpected re-analysis")),patch("structure_tools.analyze",side_effect=AssertionError("unexpected structural re-analysis")):
                assert plan_regions(doc,cached)==uncached
        for profile,n in (("Fast",0),("Balanced",1),("Precision",2)):
            calls=[]
            def light(image,out,psm,dpi):
                calls.append(psm)
                return tsv(bad if profile=="Balanced" or len(calls)==2 else good)
            out,report,w=hybrid_assist(src,base,policy(profile,cached),light,None,print)
            assert report["audit_pages"]==n,(profile,report)
            assert MARKERS.findall(out)==MARKERS.findall(base)
            assert out==base and len(calls)==n
            if profile=="Balanced":assert report["audit_skipped_scans"]==1
        assert src.read_bytes()==original
        # Two independent uncertain folios need only one Marker invocation.
        folios=root/"folios.pdf"
        with pymupdf.open() as doc:
            for _ in range(2):
                p=doc.new_page(width=600,height=800)
                p.insert_text((295,780),"Is",fontsize=10)
            doc.save(folios)
        inf=inspect_pdf(folios);inf.printed=[(None,"ausente"),(None,"ausente")]
        calls=[];reads=iter(("52","53"))
        def light(*args):return tsv(next(reads))
        def mk(pdf,out):
            calls.append(pdf)
            with pymupdf.open(pdf) as doc:
                assert len(doc)==2 and all(not p.get_text().strip() for p in doc)
            return marker(0)+"52\n\n"+marker(1)+"53"
        result,w=review_folios(folios,inf,{},light,mk,print,mode="balanced")
        assert len(calls)==1 and result["marker_batches"]==1 and result["tesseract_reads"]==2
        assert inf.printed==[("52","ocr"),("53","ocr")]
    times=Timings()
    with times.measure("test"):pass
    assert times.counts["test"]==1 and "test:" in times.summary()
    print("OK: performance policy, cached geometry equivalence, risk routing, physical markers, batched folios and timings.")
if __name__=="__main__":run()
