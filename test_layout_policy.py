"""Mixed adaptive layout regression, controlled engine stub, true page mapping."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
import pymupdf
from alternate_engine import convert_chunks
from layout_policy import correspondence, needs_retry, prefer_retry
from pdf_tools import MARKERS
from layout_tools import analyze_layout, edge_plan, safe_gutter
from structure_tools import analyze
from layout_policy import choose_layout


def prose(page, label):
    sentences=[
        "A researcher reads a printed source with care before quoting the relevant evidence",
        "The author introduces a distinction between different forms of public inquiry",
        "This passage develops the argument through several related observations from history",
        "Reliable notes help a reader locate the context of an earlier philosophical claim",
        "Readers may want to revisit a precise sentence rather than a general description",
        "The physical location of each passage matters when comparing two separate editions",
        "A careful scholar distinguishes the words actually printed from later interpretation",
        "Different accounts of the subject can be evaluated against the original documents",
        "Historical terminology is often specific to an intellectual tradition or period",
        "In the following discussion one can examine several alternatives without prejudice",
        "The chapter returns to the question of reliable evidence and scholarly investigation",
        "A single text may be translated in subtly different ways by different editors",
        "Every reference should be checked against the original publication whenever possible",
    ]
    for i, sentence in enumerate(sentences):
        page.insert_text((55, 105 + 22*i),f"{label} {sentence} {i+100}.",fontsize=10)


def test():
    with TemporaryDirectory() as tmp:
        source=Path(tmp)/"mixed.pdf"
        with pymupdf.open() as doc:
            prose(doc.new_page(width=600,height=800),"FIRST")
            page=doc.new_page(width=600,height=800)
            for y in range(100,300,40):
                page.insert_text((50,y), "Data category",fontsize=12)
                page.insert_text((360,y), "Numeric value 42",fontsize=12)
            page.draw_rect(pymupdf.Rect(40,75,550,315))
            prose(doc.new_page(width=600,height=800),"THIRD")
            doc.new_page(width=600,height=800)
            prose(doc.new_page(width=600,height=800),"FIFTH")
            doc.save(source)
        raw=source.read_bytes()
        with pymupdf.open(source) as doc:
            pages,heads,feet,folios=analyze_layout(doc)
            for i,expected in ((0,"geometry"),(1,"full"),(2,"geometry"),(4,"geometry")):
                top,bottom=edge_plan(pages[i],heads[i],feet[i],folios[i])
                g=safe_gutter(pages[i],top|bottom)
                plan=analyze(doc[i],pages[i],g)
                route,reason=choose_layout(doc[i],pages[i],plan,top|bottom,g,True)
                assert route==expected,(i,route,reason)

            # Stub only the inaccessible Windows Markdown API. The real
            # preparation, selective batching, source-order reassembly and
            # routing validation are exercised.
            state={"full":True}; calls=[]
            def setter(enabled):
                state["full"]=enabled
            def fake(clean, **kwargs):
                ids=list(kwargs.get("pages",range(len(clean))))
                calls.append((state["full"],ids))
                blocks=[]
                for i in ids:
                    text=clean[i].get_text(sort=True)
                    if "THIRD" in text and not state["full"]:
                        text=text.replace("THIRD","WRONG").replace("100.","")
                    if "FIFTH" in text and not state["full"]:
                        # Trigger a retry, then ensure a worse full candidate
                        # cannot discard yet more numeric tokens.
                        text=text.replace("100.","")
                    if "FIFTH" in text and state["full"]:
                        text=text.replace("100.","").replace("101.","")
                    blocks.append({"text":text,"metadata":{"page_number":i+1}})
                return blocks
            out=StringIO()
            args=SimpleNamespace(no_images=True,headers=True,footers=True,layout_mode="adaptive")
            with patch("alternate_engine.layout_switch",return_value=setter),redirect_stdout(StringIO()) as log:
                report=convert_chunks(doc,fake,args,out)
            result=out.getvalue()
            assert [int(x) for x in MARKERS.findall(result)]==list(range(5)),result
            assert result.index("FIRST")<result.index("Data category")<result.index("THIRD")<result.index("FIFTH")
            assert "WRONG" not in result and result.count("Page has no extracted text.")==1
            assert report["retry_attempted"]==2 and report["retry_accepted"]==1, report
            assert report["geometry_pages"]==2 and report["neural_pages"]==2 and report["no_text_pages"]==1,report
            assert calls[0][0] is False and calls[1][0] is True,calls
            assert "PDF worker timing:" in log.getvalue() and "geometry kept for review" in log.getvalue()
            assert source.read_bytes()==raw
            # Full and Geometry modes are explicit A/B controls; geometry
            # must not run a retry just because correspondence is weak.
            for mode,full in (("geometry",False),("full",True)):
                calls.clear()
                args.layout_mode=mode
                with patch("alternate_engine.layout_switch",return_value=setter),redirect_stdout(StringIO()):
                    report=convert_chunks(doc,fake,args,StringIO())
                assert all(call[0]==full for call in calls) and report["retry_attempted"]==0,(mode,calls,report)
            # Missing switch is safe in Adaptive; explicit Geometry must
            # explain that it cannot be selected instead of silently changing it.
            args.layout_mode="adaptive"
            with patch("alternate_engine.layout_switch",return_value=None),redirect_stdout(StringIO()):
                report=convert_chunks(doc,fake,args,StringIO())
            assert report["effective"]=="full"
            args.layout_mode="geometry"
            with patch("alternate_engine.layout_switch",return_value=None):
                try:
                    convert_chunks(doc,fake,args,StringIO())
                except RuntimeError as exc:
                    assert "does not support" in str(exc)
                else:
                    raise AssertionError("Geometry selection was silently ignored")
            # Wrong per-page metadata must never be reassigned a folio.
            args.layout_mode="full"
            def bad(clean,**kwargs):
                return [{"text":p.get_text(),"metadata":{"page_number":999}} for p in clean]
            with patch("alternate_engine.layout_switch",return_value=setter),redirect_stdout(StringIO()):
                try:convert_chunks(doc,bad,args,StringIO())
                except RuntimeError as exc:assert "page identity" in str(exc)
                else:raise AssertionError("Bad page index accepted")
    a=correspondence("This source records 42 items.","This source records items.")
    b=correspondence("This source records 42 items.","This source records 42 items.")
    assert needs_retry(a) and prefer_retry(a,b) and not prefer_retry(b,a)
    print("OK: adaptive routing, batched subset page mapping, conservative retry, explicit controls, unsupported API, immutable source.")

if __name__=="__main__":
    test()
