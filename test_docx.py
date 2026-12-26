"""Native DOCX regression using a deterministic WordprocessingML package.
Tests need only Python stdlib + existing GUI modules (no Office/Marker).
"""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch
import json
import queue
import zipfile
from docx_engine import convert_docx
from marker_desktop import Engine

W="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PR="http://schemas.openxmlformats.org/package/2006/relationships"
PREFIX=f'<w:document xmlns:w="{W}" xmlns:r="{R}" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><w:body>'
SUFFIX="</w:body></w:document>"
BREAK="<w:lastRenderedPageBreak/>"
STYLES=f'''<w:styles xmlns:w="{W}">
<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:pPr><w:outlineLvl w:val="0"/></w:pPr></w:style>
<w:style w:type="character" w:styleId="Emphasis"><w:rPr><w:i/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="ListNumber"><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr></w:style>
</w:styles>'''
NUM=f'''<w:numbering xmlns:w="{W}"><w:abstractNum w:abstractNumId="4"><w:lvl w:ilvl="0"><w:start w:val="3"/><w:numFmt w:val="decimal"/><w:lvlText w:val="%1."/></w:lvl></w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="4"/></w:num></w:numbering>'''
RELS=f'''<Relationships xmlns="{PR}">
<Relationship Id="rHeader" Type="{R}/header" Target="header1.xml"/>
<Relationship Id="rFooter" Type="{R}/footer" Target="footer1.xml"/>
<Relationship Id="rLink" Type="{R}/hyperlink" Target="https://example.org/" TargetMode="External"/>
<Relationship Id="rImage" Type="{R}/image" Target="media/img.png"/>
<Relationship Id="rRemoteImage" Type="{R}/image" Target="https://example.org/image.png" TargetMode="External"/>
</Relationships>'''
ROOT_RELS=f'<Relationships xmlns="{PR}"><Relationship Id="rMain" Type="{R}/officeDocument" Target="word/document.xml"/></Relationships>'
FOOT=f'''<w:footnotes xmlns:w="{W}"><w:footnote w:id="-1" w:type="separator"><w:p><w:r><w:separator/></w:r></w:p></w:footnote><w:footnote w:id="42"><w:p><w:r><w:footnoteRef/><w:t>Fuente: Banco Central.</w:t></w:r></w:p></w:footnote></w:footnotes>'''
END=f'''<w:endnotes xmlns:w="{W}"><w:endnote w:id="7"><w:p><w:r><w:endnoteRef/><w:t>Nota final económica.</w:t></w:r></w:p></w:endnote></w:endnotes>'''
CORE='''<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Entorno económico</dc:title><dc:creator>Autora de prueba</dc:creator><dc:language>es</dc:language></cp:coreProperties>'''
APP='<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"><Application>Microsoft Word</Application><Pages>9</Pages></Properties>'

def make(path,body,extras=None):
    content={"word/document.xml":PREFIX+body+SUFFIX,"word/styles.xml":STYLES,"word/numbering.xml":NUM,
             "word/_rels/document.xml.rels":RELS,"_rels/.rels":ROOT_RELS,"word/footnotes.xml":FOOT,"word/endnotes.xml":END,
             "word/header1.xml":f'<w:hdr xmlns:w="{W}"><w:p><w:r><w:t>CABECERA</w:t></w:r></w:p></w:hdr>',
             "word/footer1.xml":f'<w:ftr xmlns:w="{W}"><w:p><w:r><w:t>PIE</w:t></w:r></w:p></w:ftr>',
             "docProps/core.xml":CORE,"docProps/app.xml":APP,
             "word/media/img.png":bytes.fromhex("89504e470d0a1a0a")}
    if extras:content.update(extras)
    with zipfile.ZipFile(path,"w",zipfile.ZIP_DEFLATED) as z:
        for n,v in content.items():z.writestr(n,v)

def p(text):return "<w:p><w:r><w:t>"+text+"</w:t></w:r></w:p>"

def body():
    return '''<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Indicadores</w:t></w:r></w:p>
<w:p><w:r><w:rPr><w:b/><w:i/><w:u w:val="single"/></w:rPr><w:t>PIB</w:t></w:r><w:r><w:t xml:space="preserve"> en España; </w:t></w:r><w:r><w:rPr><w:rStyle w:val="Emphasis"/></w:rPr><w:t>inflación</w:t></w:r><w:r><w:t xml:space="preserve"> antes </w:t>'''+BREAK+'''<w:t>después</w:t><w:footnoteReference w:id="42"/><w:t>.</w:t></w:r><w:r><w:endnoteReference w:id="7"/></w:r></w:p>
<w:p><w:r><w:rPr><w:vertAlign w:val="superscript"/></w:rPr><w:t>2</w:t></w:r><w:r><w:rPr><w:vertAlign w:val="subscript"/></w:rPr><w:t>1</w:t></w:r></w:p>
<w:p><w:hyperlink r:id="rLink"><w:r><w:t>Datos abiertos</w:t></w:r></w:hyperlink><w:del><w:r><w:delText>Texto borrado</w:delText>'''+BREAK+'''</w:r></w:del><w:ins><w:r><w:t>Texto vigente</w:t></w:r></w:ins></w:p>
<w:p><w:r><w:br w:type="page"/></w:r><w:r><w:t>Salto manual</w:t></w:r></w:p>
<w:p><w:pPr><w:pStyle w:val="ListNumber"/></w:pPr><w:r><w:t>Primero</w:t></w:r></w:p>
<w:p><w:pPr><w:pStyle w:val="ListNumber"/></w:pPr><w:r><w:t>Segundo</w:t></w:r></w:p>
<w:tbl><w:tr><w:trPr><w:tblHeader/></w:trPr><w:tc><w:tcPr><w:gridSpan w:val="2"/></w:tcPr><w:p><w:r><w:t>Variables</w:t></w:r></w:p></w:tc></w:tr>
<w:tr><w:tc><w:tcPr><w:vMerge w:val="restart"/></w:tcPr><w:p><w:r><w:t>PIB real</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>1,2%</w:t></w:r></w:p></w:tc></w:tr>
<w:tr><w:tc><w:tcPr><w:vMerge/></w:tcPr><w:p/></w:tc><w:tc><w:p><w:r>'''+BREAK+'''<w:t>2,4%</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
<w:p><w:r><w:drawing><a:blip r:embed="rImage"/></w:drawing></w:r></w:p>
<w:p><w:r><w:drawing><a:blip r:link="rRemoteImage"/></w:drawing></w:r></w:p>
<w:p><w:pPr><w:sectPr><w:headerReference w:type="default" r:id="rHeader"/><w:footerReference w:type="default" r:id="rFooter"/><w:pgNumType w:start="4" w:fmt="lowerRoman"/><w:type w:val="nextPage"/></w:sectPr></w:pPr><w:r><w:t>Fin sección</w:t></w:r></w:p>
<w:p><w:r><w:t>Segunda sección</w:t></w:r></w:p>
<w:sectPr><w:pgNumType w:start="12" w:fmt="decimal"/></w:sectPr>'''

def read_result(src,stage,**opts):
    stage.mkdir()
    r=convert_docx(src,stage,opts,emit=lambda _:None)
    return r,r.path.read_text()

def run():
    with TemporaryDirectory() as t:
        root=Path(t); src=root/"Economía.docx"
        make(src,body())
        before=src.read_bytes()
        r,md=read_result(src,root/"stage",headers=True,footers=True,no_images=False)
        assert src.read_bytes()==before
        assert r.pages==2 and r.sections==2
        assert md.count("[DOCX saved page segment:")==3,md
        assert md.index("antes")<md.index("segment: 2")<md.index("después"),md
        assert "Título inventado" not in md and "Página editorial:" not in md
        assert '"last saved layout segments' in md
        assert 'docx_cached_page_count_unverified: 9' in md and 'docx_saved_segment_count: 3' in md
        assert "## Footnotes (DOCX source IDs" in md and "Fuente: Banco Central." in md and "Nota final económica." in md
        assert 'href="#docx-footnotes-42"' in md and 'id="docx-footnotes-42"' in md
        assert "Texto borrado" not in md and "Texto vigente" in md
        assert '### Indicadores' not in md and '# Indicadores' in md
        assert "<u>PIB</u>" in md and "<em>inflación</em>" in md and "<sup>2</sup><sub>1</sub>" in md
        assert 'colspan="2"' in md and 'rowspan="2"' in md and '2,4%' in md
        assert "3. Primero" in md and "4. Segundo" in md
        assert "[Datos abiertos](https://example.org/)" in md
        assert "Salto manual" in md and "No page number assigned" in md
        assert "CABECERA" in md and "PIE" in md
        assert "[Declared page numbering: start=4, fmt=lowerRoman" in md
        assert "images/image-0001.png" in md and (root/"stage/images/image-0001.png").is_file()
        assert "Image unavailable" in md and "externally" in " ".join(r.warnings)
        # Same source with user-selected style/header/footer/image switches.
        r,md=read_result(src,root/"plain",headers=False,footers=False,no_images=True,bold=False,italic=False,underline=False,scripts=False,yaml=False)
        assert "CABECERA" not in md and "PIE" not in md and "![" not in md
        assert "<strong>" not in md and "<em>" not in md and "<u>" not in md and "<sup>2</sup>" not in md
        assert "Fuente: Banco Central." in md
        assert not md.startswith("---")
        # No layout markers: even a cached page count and explicit manual break
        # do NOT create a page number. Structural locators are still present.
        no=root/"No pagination.docx"
        make(no,p("Uno")+p("Dos")+'''<w:p><w:r><w:br w:type="page"/><w:t>Tres</w:t></w:r></w:p><w:sectPr><w:pgNumType w:start="15"/></w:sectPr>''')
        r,md=read_result(no,root/"nop")
        assert r.pages==0 and "saved page segment:" not in md and "docx_saved_segment_count: null" in md
        assert "[DOCX section: 1 | Paragraph: 2]" in md and "No page number assigned" in md
        assert "no usable saved layout" in " ".join(r.warnings)
        # Tests actual GUI worker, automatic mode, no installed Marker,
        # no PDF preflight, native staged publication and source basename.
        out=root/"out";out.mkdir();events=queue.Queue()
        with patch("marker_desktop.build_command",side_effect=AssertionError("External command must not run")),patch("marker_desktop.inspect_pdf",side_effect=AssertionError("PDF preflight must not run")):
            Engine(events).convert(("job",src,{},out/"Economía.md"),None,out,{"engine":"Automatic","mode":"fast","pages":True,"yaml":True,"no_images":False})
        done=next(e for e in events.queue if e[0]=="done")
        assert done[2]=="Completed (review)",list(events.queue)
        result=(out/"Economía.md").read_text()
        assert 'converter: "Native DOCX (Open XML)"' in result and 'app_version: "5.8"' in result
        from urllib.parse import unquote
        assert "Economía_assets/images/image-0001.png" in unquote(result)
        assert (out/"Economía_assets/images/image-0001.png").is_file()
        assert not list(out.glob(".foliomark-temp-*"))
        # Cancellation and invalid packages fail without publishing.
        stop=Event();stop.set()
        try:convert_docx(src,root,{},stop=stop)
        except RuntimeError:pass
        else:raise AssertionError("Cancellation not respected")
        bad=root/"bad.docx";bad.write_bytes(b"not a zip")
        try:convert_docx(bad,root,{})
        except ValueError:pass
        else:raise AssertionError("Malformed file not rejected")
        # Disallow XML entities and external resource retrieval.
        make(bad,"",{"word/document.xml":'<!DOCTYPE x [<!ENTITY a "bad">]>'+PREFIX+"&a;"+SUFFIX})
        try:convert_docx(bad,root,{})
        except ValueError:pass
        else:raise AssertionError("Unsafe XML not rejected")
    print("OK: native DOCX; saved boundaries; structural locators; sections; notes; styles; merges; metadata; images; safe routing; cancellation; invalid XML.")

if __name__=="__main__":run()
