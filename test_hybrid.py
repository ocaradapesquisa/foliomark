"""Offline regression tests for OCR routing and evidence integration.
No model downloads; use mock TSV and Marker outputs for deterministic tests.
"""
import tempfile
from pathlib import Path
import pymupdf
from hybrid_ocr import (OcrWord,full_page_differences,hybrid_assist,
                        page_profile,parse_tsv)
from pdf_tools import MARKERS

HEADER="level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
def tsv(text,confidence=95):
    return HEADER+"\n".join(f"5\t1\t1\t1\t1\t{i+1}\t{i*65}\t50\t50\t20\t{confidence}\t{v}" for i,v in enumerate(text.split()))
def marker(i):return "{"+str(i)+"}"+"-"*48+"\n\n"

def run():
    old="We carefully read the printed exactty word within this original page."
    correct=old.replace("exactty","exactly")
    organized=old.replace("exactty","**exactty**")
    lines=parse_tsv(tsv(correct))
    new,changes,reviews,candidates,*_=full_page_differences(organized,lines,500)
    assert new==organized and not changes and ("exactty","exactly") in reviews and ("exactty","exactly") in candidates
    new,changes,reviews,candidates,*_=full_page_differences(organized,parse_tsv(tsv(correct,60)),500)
    assert new==organized and not changes and not candidates
    joined="We carefully read the printed brokenword within this original page."
    fixed,changes,*_=full_page_differences(joined,parse_tsv(tsv(joined.replace("brokenword","broken word"))),500)
    assert fixed==joined.replace("brokenword","broken word") and len(changes)==1
    lines=parse_tsv(tsv(correct))
    _,_,_,cand,*_=full_page_differences(organized+"\n\n"+organized,lines,500)
    assert not cand
    with tempfile.TemporaryDirectory() as td:
        root=Path(td);src=root/"scan.pdf"
        with pymupdf.open() as orig:
            p=orig.new_page()
            p.insert_text((30,55),correct,fontsize=10)
            pix=p.get_pixmap(dpi=120,alpha=False)
        with pymupdf.open() as doc:
            page=doc.new_page()
            page.insert_image(page.rect,pixmap=pix)
            page.insert_text((30,55),old,fontsize=10,render_mode=3)
            assert page_profile(page)[0]=="scan/text layer"
            page2=doc.new_page();page2.insert_text((30,55),old,fontsize=10)
            assert page_profile(page2)[0]=="native/mixed"
            doc.save(src)
        text=marker(0)+organized+"\n\n"+marker(1)+organized+"\n"
        original=src.read_bytes();calls=[]
        def light(image,out,psm,dpi):
            assert image.is_file() and psm==3
            calls.append(psm)
            return tsv(correct)
        def marker_good(pdf,out):
            with pymupdf.open(pdf) as doc:
                assert len(doc)==1 and not doc[0].get_text()
            return marker(0)+correct
        def marker_wrong(pdf,out):return marker(0)+old.replace("exactty","exacts")
        result,report,issues=hybrid_assist(src,text,{},light,marker_good,print)
        assert len(calls)==1 and report["audit_pages"]==1
        assert result.count("**exactly**")==1 and result.count("**exactty**")==1
        assert report["marker_repairs"]==1 and report["review_differences"]==0
        assert MARKERS.findall(result)==MARKERS.findall(text) and src.read_bytes()==original
        result,report,issues=hybrid_assist(src,text,{},light,marker_wrong,print)
        assert result==text and report["marker_repairs"]==0 and report["review_differences"]==1
        result,report,issues=hybrid_assist(src,text,{"ocr_audit":False},light,marker_good,print)
        assert result==text and not report["audit_pages"]
        result,report,issues=hybrid_assist(src,text,{},light,None,print)
        assert result==text and report["review_differences"]==1
        result,report,issues=hybrid_assist(src,marker(9)+old,{},light,marker_good,print)
        assert issues and report["accepted_regions"]==0
    print("OK: native/scan routing, high-confidence spacing, independent consensus, disagreement rejection, disabled audit, exact markers and source preservation.")
if __name__=="__main__":run()
