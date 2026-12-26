"""Synthetic EPUB2/3 tests: order, real page landmarks, references, no fake pages."""
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile,ZIP_DEFLATED
import json,re
from epub_engine import convert_epub,anchor_id
from output_tools import publish_flat
CONTAINER='''<?xml version="1.0"?><container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0"><rootfiles><rootfile full-path="OPS/book.opf" media-type="application/oebps-package+xml"/></rootfiles></container>'''
HEAD='''<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"><head><title>Chapter</title></head><body>'''
TAIL='</body></html>'
PACKAGE='''<package xmlns="http://www.idpf.org/2007/opf" xmlns:dc="http://purl.org/dc/elements/1.1/" version="3.0" unique-identifier="uid"><metadata><dc:title>A Research Book</dc:title><dc:creator>Author Test</dc:creator><dc:language>en</dc:language><dc:identifier id="uid">urn:isbn:9780123456789</dc:identifier><meta property="schema:pageBreakSource">ISBN print edition 123</meta></metadata><manifest><item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/><item id="two" href="chap2.xhtml" media-type="application/xhtml+xml"/><item id="one" href="sub/chap1.xhtml" media-type="application/xhtml+xml"/><item id="notes" href="notes.xhtml" media-type="application/xhtml+xml"/><item id="image" href="pic.png" media-type="image/png"/></manifest><spine><itemref idref="one"/><itemref idref="two"/></spine></package>'''
NAV=HEAD+'''<nav epub:type="toc"><ol><li><a href="sub/chap1.xhtml">First</a></li></ol></nav><nav epub:type="page-list" hidden="hidden"><ol><li><a href="sub/chap1.xhtml">39</a></li><li><a href="sub/chap1.xhtml#p40">40</a></li><li><a href="chap2.xhtml#p41">41</a></li></ol></nav>'''+TAIL
ONE=HEAD+'''<h1>First chapter</h1><p>Text before <em>emphasis <span id="p40" epub:type="pagebreak" aria-label="Page 40"/>after the boundary</em> remains here. <a epub:type="noteref" href="../notes.xhtml#n1"><sup>1</sup></a></p><p>Legacy&nbsp;entity. <u>underlined</u> and <strong>bold</strong>.</p><img src="../pic.png" alt="An illustration"/><script>alert("no");</script>'''+TAIL
TWO=HEAD+'''<h2 id="p41">Second chapter</h2><p>Second chapter words. <a href="sub/chap1.xhtml#p40">Back</a></p><table><tr><th>Year</th><th>Value</th></tr><tr><td>2026</td><td>11</td></tr></table>'''+TAIL
NOTES=HEAD+'''<aside id="n1" epub:type="footnote"><p>Note from the source.</p></aside>'''+TAIL
def make(path,docs):
    with ZipFile(path,"w",ZIP_DEFLATED) as z:
        z.writestr("mimetype","application/epub+zip");z.writestr("META-INF/container.xml",CONTAINER)
        for k,v in docs.items():z.writestr(k,v)
def read_result(path):
    raw=path.read_text();_,yaml,body=raw.split("---",2);meta=dict((k,json.loads(v)) for l in yaml.splitlines() if l for k,v in [l.split(": ",1)])
    return meta,body
def run():
    with TemporaryDirectory() as td:
        root=Path(td);src=root/"Book.epub";stage=root/"stage";stage.mkdir()
        components={"OPS/book.opf":PACKAGE,"OPS/nav.xhtml":NAV,"OPS/sub/chap1.xhtml":ONE,"OPS/chap2.xhtml":TWO,"OPS/notes.xhtml":NOTES,"OPS/pic.png":b"\x89PNG\r\n\x1a\n"}
        make(src,components);before=src.read_bytes()
        res=convert_epub(src,stage,dict(no_images=True),lambda x:None)
        meta,md=read_result(res.path)
        assert res.sections==3 and res.pages==3,(res,md)
        assert [m["label"] for m in meta["epub_page_breaks"]]==["39","40","41"]
        assert meta["author"]=="Author Test" and meta["isbn"]==["9780123456789"]
        assert meta["schema:pageBreakSource"]=="ISBN print edition 123"
        assert md.index("First chapter")<md.index("Second chapter")<md.index("Note from the source.")
        assert md.index("emphasis")<md.index("Página do EPUB (page-list + pagebreak): 40")<md.index("after the boundary")
        assert '<em>' in md and '</em>' in md and '<u>underlined</u>' in md and '<strong>bold</strong>' in md
        assert 'href="#'+anchor_id("OPS/notes.xhtml","n1")+'"' in md
        assert 'id="'+anchor_id("OPS/notes.xhtml","n1")+'"' in md
        assert 'Legacy\xa0entity' in md and "<table>" in md and "alert(" not in md and "An illustration" in md
        assert not list(stage.glob("epub-images/*"))
        assert src.read_bytes()==before
        # The same page label from a whole-resource page-list is emitted only once.
        assert md.count("Página do EPUB (page-list): 39")==1
        # Images are published with rewritten relative references.
        stage2=root/"stage2";stage2.mkdir()
        res=convert_epub(src,stage2,dict(no_images=False),lambda x:None)
        dest=root/"Book.md"
        assert publish_flat(res.path,stage2,dest)==1
        assert (root/"Book_assets").is_dir() and "Book_assets/" in dest.read_text()
        # Exercise the application's actual Automatic routing without installed Marker.
        from queue import Queue
        from marker_desktop import Engine
        events=Queue();dest=root/"Automatic.md"
        Engine(events).convert(("book",src,{},dest),None,root,{"engine":"Automatic","mode":"fast","pages":True,"yaml":True,"no_images":True})
        logs=list(events.queue)
        assert dest.is_file() and "Página do EPUB (page-list + pagebreak): 40" in dest.read_text(),logs
        assert any(x[0]=="done" and x[2].startswith("Completed") for x in logs),logs
        # EPUB2 NCX page target, no invented pages in a plain reflowable book.
        p2=PACKAGE.replace('version="3.0"','version="2.0"').replace('<spine>','<spine toc="ncx">').replace('<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>','<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>')
        ncx='''<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1"><pageList><pageTarget id="p41" value="41" type="normal"><navLabel><text>41</text></navLabel><content src="chap2.xhtml#p41"/></pageTarget></pageList></ncx>'''
        components2=dict(components,**{"OPS/book.opf":p2,"OPS/toc.ncx":ncx,"OPS/sub/chap1.xhtml":ONE.replace('epub:type="pagebreak" aria-label="Page 40"','')})
        make(src,components2);stage3=root/"stage3";stage3.mkdir()
        res=convert_epub(src,stage3,{},lambda x:None);meta,md=read_result(res.path)
        assert res.pages==1 and meta["epub_page_breaks"][0]["origin"]==["NCX pageList"]
        components2["OPS/toc.ncx"]=ncx.replace('<pageList>','<navMap>').replace('</pageList>','</navMap>')
        make(src,components2);stage4=root/"stage4";stage4.mkdir()
        res=convert_epub(src,stage4,{},lambda x:None);meta,md=read_result(res.path)
        assert res.pages==0 and "Página do EPUB" not in md and "[Seção EPUB: 1" in md
        # Conflicting inline and page-list values are explicitly unconfirmed.
        bad=dict(components);bad["OPS/nav.xhtml"]=NAV.replace('href="sub/chap1.xhtml#p40">40','href="sub/chap1.xhtml#p40">99')
        make(src,bad);stage5=root/"stage5";stage5.mkdir()
        res=convert_epub(src,stage5,{},lambda x:None);meta,md=read_result(res.path)
        assert meta["epub_page_breaks"][1]["label"] is None and "conflitante" in md
        # No invented output from an encrypted text resource.
        bad["META-INF/encryption.xml"]='<encryption><EncryptedData><CipherData><CipherReference URI="OPS/sub/chap1.xhtml"/></CipherData></EncryptedData></encryption>'
        make(src,bad)
        try:convert_epub(src,stage5,{},lambda x:None)
        except ValueError as e:assert "encrypted" in str(e)
        else:raise AssertionError("encrypted XHTML must not be parsed")
    print("OK: EPUB2/3 spine order, page-list/inline and NCX landmarks, exact boundaries, conflicts, linked notes, styles, metadata, assets, no fabricated pagination or DRM bypass.")
if __name__=="__main__":run()
