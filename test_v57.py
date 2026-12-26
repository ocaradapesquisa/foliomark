"""Foliomark 5.7 regression: actual source geometry and safe final publication."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
import io,re,queue
import pymupdf
from layout_tools import analyze_layout,edge_plan,restore_opening_titles
from numeral_tools import roman_value,to_roman
from pdf_tools import inspect_pdf,parse_rules,editorial_at,page_labels,MARKERS
from structure_tools import analyze,render
from alternate_engine import convert_chunks
from output_tools import JobStage,publish_retry,recover_publication
from test_hybrid import marker
from test_epub import make,PACKAGE,NAV,ONE,TWO,NOTES
from marker_desktop import Engine

def centered(page,text,y,size):
    page.insert_text(((page.rect.width-pymupdf.get_text_length(text,fontsize=size))/2,y),text,fontsize=size)

def run():
    with TemporaryDirectory() as td:
        root=Path(td)
        src=root/"frontmatter.pdf"
        with pymupdf.open() as d:
            # Mixed case, alternating positions, a damaged/absent Roman numeral,
            # and a transition to Arabic numbering without invented folios.
            for i,label in enumerate(("viii","IX",None,"xi","XII","1","2","3")):
                p=d.new_page(width=600,height=800)
                if i<5:
                    p.insert_text((160,48),"PREFACE TO THE THIRD EDITION",fontsize=11)
                    if label:
                        p.insert_text((42 if i%2==0 else 535,48),label,fontsize=11)
                else:
                    p.insert_text((210,48),"INTRODUCTION",fontsize=11)
                    p.insert_text((42 if i%2==0 else 535,48),label,fontsize=11)
                for j in range(12):p.insert_text((45,110+j*19),"This is an unchanged research paragraph for testing.",fontsize=11)
            p=d.new_page(width=600,height=800)
            centered(p,"CHAPTER IV",45,11)
            for j in range(12):p.insert_text((45,100+j*19),"A chapter identifier is not a printed folio.",fontsize=11)
            d.save(src)
        info=inspect_pdf(src)
        assert info.printed[:8]==[("viii","lido"),("ix","lido"),("x","deduzido"),("xi","lido"),("xii","lido"),("1","lido"),("2","lido"),("3","lido")],info.printed
        # Chapter IV is not read as a folio. Inference must never mark it direct.
        assert info.printed[8][0]!="iv",info.printed
        assert roman_value("xxiii")==23 and roman_value("IIII") is None and to_roman(32)=="xxxii"
        rules=parse_rules("1:iv; 5:1; 9:-")
        assert editorial_at(2,rules)=="v" and editorial_at(5,rules)==1 and editorial_at(9,rules) is None
        text="".join(marker(n)+"Page contents.\n\n" for n in range(9))
        labeled,n,_=page_labels(text,{},True,info,False,False,"Ambas",True)
        assert n==9 and "Página editorial (lida na camada textual): viii" in labeled and "Página editorial (inferida): x" in labeled
        # Opening titles are not redacted merely because their wording is later
        # repeated in the running header. Source layout proves the distinction.
        pdf=root/"opening.pdf"
        with pymupdf.open() as d:
            p=d.new_page(width=600,height=800)
            centered(p,"PREFACE TO THE SECOND EDITION",60,18)
            for j in range(12):p.insert_text((45,110+j*19),"The original paragraph preserves the source.",fontsize=11)
            for i in range(2):
                p=d.new_page(width=600,height=800)
                centered(p,"PREFACE TO THE SECOND EDITION",48,10)
                p.insert_text((535,48),("xii","xiii")[i],fontsize=10)
                for j in range(12):p.insert_text((45,95+j*19),"The original paragraph preserves the source.",fontsize=11)
            d.save(pdf)
        with pymupdf.open(pdf) as d:
            g,h,f,folios=analyze_layout(d)
            assert 0 in g[0].protected_titles and 0 not in edge_plan(g[0],h[0],f[0],folios[0])[0]
            assert not g[1].protected_titles and 0 in edge_plan(g[1],h[1],f[1],folios[1])[0]
            result,count=restore_opening_titles("The original paragraph.",g[0])
            assert count==1 and result.startswith("## PREFACE TO THE SECOND EDITION")
            assert restore_opening_titles(result,g[0])[1]==0
            # Stub just the externally installed extraction engine; the whole
            # page router and restoration are live.
            out=io.StringIO()
            def stub(clean,**kw):return [{"text":"The original paragraph."} for _ in clean]
            convert_chunks(d,stub,SimpleNamespace(no_images=True,headers=False,footers=False),out)
            assert out.getvalue().count("PREFACE TO THE SECOND EDITION")==1,out.getvalue()
            assert len(MARKERS.findall(out.getvalue()))==3
        # Bibliographic rows with aligned years and separate city column.
        bib=root/"editions.pdf"
        with pymupdf.open() as d:
            p=d.new_page(width=600,height=800)
            centered(p,"EDITIONS OF WORKS QUOTED",52,16)
            for i in range(13):
                p.insert_text((40,100+i*25),f"Reference {i+1} as printed,",fontsize=11)
                p.insert_text((395,100+i*25),("London," if i%2==0 else "Rome,"),fontsize=11)
                p.insert_text((535,100+i*25),str(1835+i),fontsize=11)
            p.insert_text((42,463),"This continuation has no independently printed year.",fontsize=11)
            d.save(bib)
        raw=bib.read_bytes()
        with pymupdf.open(bib) as d:
            g,h,f,folios=analyze_layout(d);t,b=edge_plan(g[0],h[0],f[0],folios[0])
            plan=analyze(d[0],g[0])
            assert plan.bibliography and "bibliographic" in plan.reason,plan.reason
            md=render(d[0],plan,g[0],t,b)
            assert "| Reference 1 as printed, London, | 1835 |" in md,md
            assert "| Reference 2 as printed, Rome, | 1836 |" in md
            assert "| This continuation has no independently printed year. |  |" in md
            assert md.count("as printed,")==13
            out=io.StringIO()
            convert_chunks(d,lambda *a,**k:(_ for _ in ()).throw(AssertionError("split bibliography")),SimpleNamespace(no_images=True,headers=False,footers=False),out)
            assert "| Reference 1 as printed, London, | 1835 |" in out.getvalue()
        assert bib.read_bytes()==raw
        # Late name collision (after conversion) and another between final
        # availability check and exclusive publication.
        dest_dir=root/"output";dest_dir.mkdir();dest=dest_dir/"Book.md"
        with JobStage(dest_dir) as stage:
            md=stage.temp/"final.md";md.write_text("Already converted.")
            dest.write_text("Existing document.")
            import output_tools
            actual=output_tools.publish_flat;attempt=[]
            def race(md,stage,d):
                attempt.append(d)
                if len(attempt)==1:d.write_text("Late competing document.")
                return actual(md,stage,d)
            with patch("output_tools.publish_flat",side_effect=race):
                final,count=publish_retry(md,stage.temp,dest,Path("Book.pdf"))
            assert final.name=="Book (3).md" and final.read_text()=="Already converted."
            assert dest.read_text()=="Existing document." and (dest_dir/"Book (2).md").read_text()=="Late competing document."
        assert not stage.temp.exists()
        with JobStage(dest_dir) as stage:
            md=stage.temp/"final.md";md.write_text("Completed document; no rerun.")
            manifest=stage.retain(md,Path("Recovered.pdf"))
        assert manifest.is_file() and md.is_file()
        final,n=recover_publication(manifest,dest_dir)
        assert final.name=="Recovered.md" and final.read_text()==md.read_text()
        # Actual application worker: a publication failure preserves the
        # completed EPUB output and emits a recoverable result, not a failed conversion.
        epub=root/"Test.epub"
        make(epub,{"OPS/book.opf":PACKAGE,"OPS/nav.xhtml":NAV,"OPS/sub/chap1.xhtml":ONE,"OPS/chap2.xhtml":TWO,"OPS/notes.xhtml":NOTES})
        events=queue.Queue()
        with patch("marker_desktop.publish_retry",side_effect=PermissionError("simulated publication failure")):
            Engine(events).convert(("job",epub,{},dest_dir/"Test.md"),None,dest_dir,{"engine":"Automatic","mode":"fast","pages":True,"yaml":True,"no_images":True})
        done=next(e for e in events.queue if e[0]=="done")
        assert done[2]=="Save failed (recoverable)" and Path(done[3]).is_file(),list(events.queue)
        manifest=Path(done[3]).parent/"foliomark-recovery.json"
        final,n=recover_publication(manifest,dest_dir)
        assert final.is_file() and 'app_name: "Foliomark"' in final.read_text()
    print("OK: Roman sequences/manual rules, opening title protection, source-aligned bibliographies, late collisions, recoverable publication failure.")
if __name__=="__main__":run()
