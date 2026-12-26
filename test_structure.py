"""Offline regression tests: no original PDFs or OCR models needed."""
import re
import tempfile
import io
from pathlib import Path
from types import SimpleNamespace
import pymupdf
from structure_tools import analyze,source_lines,render
from layout_tools import analyze_layout,edge_plan,safe_gutter
from pdf_tools import inspect_pdf,page_labels,parse_rules,editorial_at
from alternate_engine import convert_chunks
from folio_ocr import review_folios,bracketed_sequence


def marker(i):return "{"+str(i)+"}"+"-"*48+"\n\n"


def main():
    with tempfile.TemporaryDirectory() as td:
        src=Path(td)/"geometry.pdf"
        with pymupdf.open() as doc:
            # A scan with an extra hidden layer. Real image pixels are used
            # to verify the center gap, not repeated PDF-layer text.
            with pymupdf.open() as visual:
                p=visual.new_page(width=600,height=800)
                p.insert_text((185,50),"LIST OF ILLUSTRATIONS",fontsize=19)
                for j in range(8):
                    p.insert_text((35,85+j*30),f"{j+1}. Left column figure {j+1}",fontsize=11)
                    p.insert_text((320,85+j*30),f"{j+9}. Right column figure {j+9}",fontsize=11)
                raster=p.get_pixmap()
            p=doc.new_page(width=600,height=800);p.insert_image(p.rect,pixmap=raster)
            for _ in range(2):
                p.insert_text((185,50),"L.1ST7 OF ILLUSTRATIONS",fontsize=19,render_mode=3)
                for j in range(8):
                    p.insert_text((35,85+j*30),f"{j+1}. Left column figure {j+1}",fontsize=11,render_mode=3)
                    p.insert_text((320,85+j*30),f"{j+9}. Right column figure {j+9}",fontsize=11,render_mode=3)
            # A repeated phrase at DIFFERENT positions is not a duplicate.
            p=doc.new_page(width=600,height=800)
            for j in range(12):p.insert_text((40,70+j*18),"Repeat this sentence at different physical positions.",fontsize=11)
            # A real source folio near the bottom, not a TOC row.
            p.insert_text((295,780),"Is",fontsize=10)
            doc.save(src)
        before=src.read_bytes()
        with pymupdf.open(src) as doc:
            g,h,f,folios=analyze_layout(doc)
            t,b=edge_plan(g[0],h[0],f[0],folios[0])
            a=analyze(doc[0],g[0],safe_gutter(g[0],t|b))
            assert a.removed>=16 and a.visual,a
            md=render(doc[0],a,g[0],t,b)
            assert [int(n) for n in re.findall(r"^(\d+)\.",md,re.M)]==list(range(1,17)),md
            assert md.count("L.1ST7")==1 and md.count("Left column figure 1")==1
            assert not analyze(doc[1]).removed
            # Run the real page router/assembler; stub only the absent
            # third-party PyMuPDF4LLM function on unaffected pages.
            calls=[]
            def stub(clean,**kw):
                calls.append(len(clean))
                return [{"text":p.get_text()} for p in clean]
            out=io.StringIO()
            convert_chunks(doc,stub,SimpleNamespace(no_images=True,headers=False,footers=False),out)
            got=out.getvalue()
            assert calls==[1] and got.count("L.1ST7")==1
            assert got.count("Repeat this sentence")==12
            assert got.count("-"*48)==2
        info=inspect_pdf(src)
        assert info.structural[0]["overlapping_lines_removed"]>=16
        bad=marker(0)+"Unrelated text\n\n"+marker(1)+"Unrelated text\n"
        labelled,n,w=page_labels(bad,{1:48,2:None},True,info,False,True,"Ambas",trusted_physical=True)
        assert n==2 and "[Página do PDF: 1 | Página editorial (manual): 48]" in labelled and w
        assert page_labels(bad,{},True,info,False)[0]==bad
        assert parse_rules("1:48; 2:-")=={1:48,2:None} and editorial_at(2,{1:48,2:None}) is None
        # Conflicting or low-confidence folio reads must not assign a number.
        header="level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
        def tsv(n):return header+f"5\t1\t1\t1\t1\t1\t10\t10\t15\t15\t95\t{n}\n"
        def agree(*args):return tsv(48)
        info.printed[1]=(None,"ausente")
        report,w=review_folios(src,info,{},agree,None,print)
        assert info.printed[1]==("48","ocr") and report["confirmed"]==1
        info.printed[1]=(None,"ausente")
        readings=iter([48,18,18])
        report,w=review_folios(src,info,{},lambda *args:tsv(next(readings)),None,print)
        assert info.printed[1]==(None,"ausente") and w
        assert bracketed_sequence([("51","lido"),("52","deduzido"),("53","lido")],1,"52","deduzido")
        assert not bracketed_sequence([("51","deduzido"),("52","deduzido"),("53","lido")],1,"52","deduzido")
        assert not bracketed_sequence([("51","lido"),("52","deduzido"),("54","lido")],1,"52","deduzido")
        seq=Path(td)/"sequence.pdf"
        with pymupdf.open() as d:
            for label in ("51","Is","53"):
                p=d.new_page(width=600,height=800)
                p.insert_text((295,780),label,fontsize=10)
            d.save(seq)
        seq_info=inspect_pdf(seq)
        seq_info.printed=[("51","lido"),("52","deduzido"),("53","lido")]
        readings=iter([tsv(52).replace("\t95\t","\t70\t"),header,header])
        report,w=review_folios(seq,seq_info,{},lambda *args:next(readings),None,print)
        assert seq_info.printed[1]==("52","ocr_sequencia") and report["sequence_corroborated"]==1
        seq_info.printed[1]=("52","deduzido")
        readings=iter([tsv(52),tsv(52),tsv(32).replace("\t95\t","\t70\t")])
        report,w=review_folios(seq,seq_info,{},lambda *args:next(readings),None,print)
        assert seq_info.printed[1]==("52","deduzido") and w
        assert src.read_bytes()==before
    print("OK: duplicate layer, 16 list entries, visual gutter, independent page routing, physical markers, folio evidence, immutable source.")

if __name__=="__main__":main()
