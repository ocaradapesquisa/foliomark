"""Citation-first routing: recover a missing layer, keep existing OCR text."""
import tempfile
from pathlib import Path
import pymupdf
from performance import policy
from ocr_assist import plan_regions,visible_gutter,PLACEHOLDER
from hybrid_ocr import hybrid_assist
from pdf_tools import MARKERS
from test_hybrid import marker,tsv

def run():
    opts=policy("Academic",{})
    assert not opts["ocr_audit"] and not opts["ocr_consensus"] and not opts["lexical_ocr"]
    assert opts["marker_fallback"] and opts["folio_mode"]=="academic"
    assert policy("Balanced",{})["lexical_ocr"]
    original="The D1ONUSIACA title is retained exactly as read from the existing text layer."
    recovered="This genuinely scanned text must be recovered even in the Academic profile."
    with tempfile.TemporaryDirectory() as td:
        src=Path(td)/"sample.pdf"
        with pymupdf.open() as raster:
            p=raster.new_page();p.insert_text((30,80),recovered,fontsize=10)
            pix=p.get_pixmap(dpi=120)
        with pymupdf.open() as doc:
            p=doc.new_page();p.insert_text((30,80),original,fontsize=10)
            p=doc.new_page();p.insert_image(p.rect,pixmap=pix)
            doc.save(src)
        raw=src.read_bytes()
        with pymupdf.open(src) as doc:
            regions,notices=plan_regions(doc,opts)
        assert regions and all(r.page==1 and r.kind=="scan" for r in regions),(regions,notices)
        calls=[]
        def light(image,out,psm,dpi):
            calls.append(psm)
            return tsv(recovered)
        def no_marker(*args):raise AssertionError("Unnecessary Marker invocation")
        base=marker(0)+original+"\n\n"+marker(1)+PLACEHOLDER
        result,report,issues=hybrid_assist(src,base,opts,light,no_marker,lambda x:None)
        assert calls and original in result and recovered in result and PLACEHOLDER not in result,(report,issues,result)
        assert report["audit_pages"]==0 and report["marker_repairs"]==0
        assert MARKERS.findall(result)==MARKERS.findall(base) and src.read_bytes()==raw
    # Small amounts of real ink must not be confused with a blank scan.
    # This deliberately sparse raster falls well below the old global
    # threshold even when antialiasing differs between MuPDF builds.
    with pymupdf.open() as raster:
        p=raster.new_page();p.insert_text((30,80),"A short scanned remark",fontsize=10)
        sparse=p.get_pixmap(dpi=120)
        blank=raster.new_page().get_pixmap(dpi=120)
        with pymupdf.open() as doc:
            doc.new_page().insert_image(pymupdf.Rect(0,0,595,842),pixmap=sparse)
            doc.new_page().insert_image(pymupdf.Rect(0,0,595,842),pixmap=blank)
            doc.new_page()
            assert visible_gutter(doc[0])==(True,None)
            assert visible_gutter(doc[1])==(False,None)
            assert visible_gutter(doc[2])==(False,None)
            regions,notices=plan_regions(doc,opts)
            assert len(regions)==1 and regions[0].page==0 and regions[0].kind=="scan",(regions,notices)
    print("OK: Academic preserves existing words, recovers missing text including sparse scans, skips blank pages and unnecessary Marker calls.")
if __name__=="__main__":run()
