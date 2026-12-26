"""Offline OCR integration smoke tests using synthetic pages and mock Marker."""
import tempfile
from pathlib import Path
import pymupdf
from ocr_assist import assist_document,plan_regions,split_ocr_output,Region,word_replacement,fallback_word
from pdf_tools import MARKERS

def marker(i):return "{"+str(i)+"}"+"-"*48+"\n\n"

def run():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        file=root/"sample.pdf"
        title="L.1ST7 OL' I ELUS' IRAIONKS"
        with pymupdf.open() as d:
            p=d.new_page()
            p.insert_text(((p.rect.width-pymupdf.get_text_length(title,fontsize=15))/2,42),title,fontsize=15)
            p.insert_text((50,100),"First body line remains unchanged and readable.",fontsize=12)
            p.insert_text((50,120),"Second body line remains unchanged and readable.",fontsize=12)
            # page 2: text rendered into an image-only PDF
            with pymupdf.open() as tmpdoc:
                pp=tmpdoc.new_page()
                for i in range(12):pp.insert_text((80,90+i*18),"A readable line in a scanned document.",fontsize=12)
                pix=pp.get_pixmap(matrix=pymupdf.Matrix(2,2),alpha=False)
                ip=d.new_page();ip.insert_image(ip.rect,pixmap=pix)
            d.new_page() # actually blank
            d.save(file)
        original=file.read_bytes()
        text=marker(0)+"**L.1ST7 OL'**\n\nFirst body line remains unchanged and readable.\n\n**I ELUS' IRAIONKS**\n\nSecond body line remains unchanged and readable.\n\n"+marker(1)+"> Page has no extracted text. Check the PDF.\n\n"+marker(2)+"> Page has no extracted text. Check the PDF.\n"
        with pymupdf.open(file) as doc:
            regions,_=plan_regions(doc,{})
            assert [(r.page,r.kind) for r in regions]==[(0,"heading"),(1,"scan")],regions
            assert regions[0].box[0]==0 and regions[0].box[2]==doc[0].rect.width
        def mock(crop,out):
            with pymupdf.open(crop) as doc:
                assert len(doc)==2
                assert all(not page.get_text().strip() for page in doc)
                assert all(page.get_images() for page in doc)
            return marker(0)+"## LIST OF ILLUSTRATIONS\n\n"+marker(1)+"Recovered text from an image-only page."
        result,report,issues=assist_document(file,text,{},mock,print)
        assert result.count("## LIST OF ILLUSTRATIONS")==1 and "IRAIONKS" not in result
        assert "First body line remains unchanged and readable." in result
        assert "Second body line remains unchanged and readable." in result
        assert "Recovered text from an image-only page." in result
        assert result.count("Page has no extracted text")==1
        assert report["accepted_regions"]==2 and len(MARKERS.findall(result))==3
        assert file.read_bytes()==original
        def mismatch(crop,out):return marker(9)+"Unrelated text."
        result,report,issues=assist_document(file,text,{},mismatch,print)
        assert result==text and report["accepted_regions"]==0 and issues
        def wrong(crop,out):return marker(0)+"A completely unrelated title.\n\n"+marker(1)+"Recovered text from an image-only page."
        result,report,issues=assist_document(file,text,{},wrong,print)
        assert "**L.1ST7 OL'**" in result and "IRAIONKS" in result and "Recovered text" in result
        assert report["accepted_regions"]==1 and issues
        def retry(crop,out):
            with pymupdf.open(crop) as doc:
                if len(doc)==2:
                    return marker(0)+"\n"+marker(1)+"Recovered text from an image-only page."
                assert len(doc)==1 and doc[0].rect.height>600
            return marker(0)+"## LIST OF ILLUSTRATIONS\n\nWrong full-page reading order."
        result,report,issues=assist_document(file,text,{},retry,print)
        assert report["accepted_regions"]==2 and report["fallback_pages"]==1
        assert "LIST OF ILLUSTRATIONS" in result and "Wrong full-page reading order" not in result
        reg=Region(0,"word",(0,0,10,10),"D1ONUSIACA","test")
        original_word="It speaks of the whole world. (D1ONUSIACA in BRYANT) stays here."
        fixed,change=word_replacement(original_word,reg,"(DIONUSIACA")
        assert change and fixed=="It speaks of the whole world. (DIONUSIACA in BRYANT) stays here."
        fixed,change=fallback_word(original_word,reg,"Unrelated column. speaks of the whole world. (DIONUSIACA other text")
        assert change and "(DIONUSIACA in BRYANT)" in fixed
        assert fallback_word(original_word,reg,"Unrelated DIONUSIACA")[1] is None
        assert fallback_word(original_word,reg,"speaks of the whole world. DIONUSIACA\nspeaks of the whole world. DIONYSIACA")[1] is None
        result,report,issues=assist_document(file,text,{},None,print)
        assert result==text and report["accepted_regions"]==0 and issues
        print("OK: isolated raster crops, anchored heading fix, page-local scan recovery, blank page, safe rejection, immutable original.")
if __name__=="__main__":run()
