"""Optional local smoke test: creates only temporary synthetic documents."""
import tempfile
from pathlib import Path
import pymupdf as fitz
from quality_tools import audit_document,strip_html_styles
from pdf_tools import MARKERS

def run():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp); pdf=root/"style.pdf"
        with fitz.open() as doc:
            page=doc.new_page()
            page.insert_text((50,70),"Heading Example",fontsize=19,fontname="hebo")
            x=50
            for text,font in [("This is ","helv"),("bold text","hebo"),(" then ","helv"),
                              ("italic text","heit"),(" with ","helv"),("underlined","helv"),(" words.","helv")]:
                page.insert_text((x,90),text,fontsize=12,fontname=font)
                w=fitz.get_text_length(text,fontname=font,fontsize=12)
                if text=="underlined":page.draw_line((x,91.5),(x+w,91.5),width=.6)
                x+=w
            for y in (110,130,150):
                page.insert_text((50,y),"Ordinary text for checking alignment and font sizes.",fontsize=12)
            doc.save(pdf)
        native="{0}"+"-"*48+"\n\n"
        text=native+"Heading Example\n\nThis is bold text then italic text with underlined words.\n\n"+"Ordinary text for checking alignment and font sizes.\n\n"*3
        original=pdf.read_bytes()
        out,issues=audit_document(pdf,text,{},print)
        assert "## <strong>Heading Example</strong>" in out,out
        assert "<strong>bold text</strong>" in out and "<em>italic text</em>" in out
        assert "<u>underlined</u>" in out
        assert not issues and len(MARKERS.findall(out))==1
        assert pdf.read_bytes()==original
        assert "<strong>" not in strip_html_styles(out,{"bold":False})
        pdf=root/"script.pdf"
        with fitz.open() as doc:
            page=doc.new_page();x=50
            for text,size,y in [("The formula x",12,90),("2",7,85),(" and chemical H",12,90),("2",7,93),("O are examples of scripts.",12,90)]:
                page.insert_text((x,y),text,fontsize=size)
                x+=fitz.get_text_length(text,fontsize=size)
            doc.save(pdf)
        out,issues=audit_document(pdf,native+"\nThe formula x2 and chemical H2O are examples of scripts.\n",{},print)
        assert "x<sup>2</sup>" in out and "H<sub>2</sub>O" in out and not issues,out
        # Verify no correction on page-marker disagreement.
        wrong="{2}"+"-"*48+"\n\nUnrelated."
        got,issues=audit_document(pdf,wrong,{},print)
        assert got==wrong and issues
        print("OK: styles, heading, page markers, unchanged PDF and scripts.")
if __name__=="__main__":
    run()
