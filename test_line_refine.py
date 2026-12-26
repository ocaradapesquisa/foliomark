"""Offline contextual OCR and source-confirmed hyphen regression test."""
import tempfile
from pathlib import Path
import pymupdf
from hybrid_ocr import OcrWord
from line_refine import discover,refine,known_hyphens,restore_known_hyphens,anchor,differences,text_reading
from pdf_tools import MARKERS

HEADER="level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
def tsv(text,confidence=95):
    return HEADER+"\n".join(f"5\t1\t1\t1\t1\t{i+1}\t{i*55}\t24\t50\t25\t{confidence}\t{v}" for i,v in enumerate(text.split()))
def marker(i):return "{"+str(i)+"}"+"-"*48+"\n\n"
def words_at(text,box,dpi=300):
    scale=dpi/72;parts=text.split()
    x0,y0,x1,y1=box;w=(x1-x0)/len(parts)
    return [OcrWord(v,92,round((x0+i*w)*scale),round((y0+2)*scale),round((w-0.3)*scale),round((y1-y0-3)*scale)) for i,v in enumerate(parts)]

def run():
    orig1="We found the old Baithuiia among ancient records."
    orig2="It was listed as Baithuiia in another source here."
    new1=orig1.replace("Baithuiia","Baithulia");new2=orig2.replace("Baithuiia","Baithulia")
    with tempfile.TemporaryDirectory() as td:
        root=Path(td)
        with pymupdf.open() as doc:
            p=doc.new_page(width=595,height=842)
            for i,t in enumerate((orig1,orig2,"The writer described a curious Life-","restoring child as written in the old text.","A different line contains the Life-restoring expression.")):
                p.insert_text((55,75+i*18),t,fontsize=12)
            from structure_tools import source_lines
            ls=source_lines(p)
            body=orig1.replace("Baithuiia","<em>Baithuiia</em>")+"\n\n"+orig2
            full=[((1,1,1,i),words_at(t,l.box)) for i,(t,l) in enumerate(zip((new1,new2),ls))]
            cs=discover(p,body,full,300,True)
            assert len(cs)==2,cs
            assert anchor(body,orig1) and anchor(body,orig2)
            outs=[new1,new2]; assert cs[0].source==orig1 and cs[1].source==orig2
            calls=[]
            def light(image,out,psm,dpi):
                calls.append(psm);return tsv(outs[len(calls)-1])
            def marker_ok(path,out):
                with pymupdf.open(path) as crop:
                    assert len(crop)==2 and all(not p.get_text().strip() for p in crop)
                    assert all(p.rect.height<150 for p in crop)
                return marker(0)+new1+"\n\n"+marker(1)+new2
            bodies=[body]
            r,edits,review,handled=refine(doc,bodies,cs,light,marker_ok,root,print)
            assert r["accepted_consensus"]==2 and "Baithuiia" not in bodies[0]
            assert "<em>Baithulia</em>" in bodies[0] and calls==[7,7]
            assert len(edits)==2 and r["review"]==0
            assert p.get_text().count("Baithuiia")==2
            # A repeated *complete line* in MD is unsafe.
            assert anchor(body+"\n"+orig1,orig1) is None
            assert differences("Number 23 remains as printed here",text_reading("Number 24 remains as printed here"))==[]
            assert differences("We read the Æsculapius reference now",text_reading("We read the Esculapius reference now"))==[]
            # Missing or disagreeing Marker evidence must preserve both original tokens.
            calls.clear();bodies=[body]
            r,edits,review,handled=refine(doc,bodies,cs,light,None,root,print)
            assert not edits and bodies==[body] and r["review"]==1
            calls.clear();bodies=[body]
            import shutil
            shutil.rmtree(root/"context-lines-out")
            def marker_disagree(path,out):
                return marker(0)+orig1+"\n\n"+marker(1)+orig2
            r,edits,review,handled=refine(doc,bodies,cs,light,marker_disagree,root,print)
            assert not edits and bodies==[body] and r["review"]==1
            # Source-confirmed compound in a different location.
            hyphen="The writer described a curious Liferestoring child as written in the old text."
            corrected,edits=restore_known_hyphens(p,hyphen,known_hyphens(doc))
            assert corrected==hyphen.replace("Liferestoring","Life-restoring") and len(edits)==1
            assert restore_known_hyphens(p,hyphen,set())[0]==hyphen
    print("OK: geometry-anchored repeated words, crop-only consensus, style retention, ambiguous anchors, no numeric/ligature edits, confirmed hyphens.")

if __name__=="__main__":run()
