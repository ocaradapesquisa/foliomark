"""Regression tests for flat MD delivery, image links, and non-overwrite."""
from pathlib import Path
import tempfile
from output_tools import unique_destination,publish_flat

def run():
    with tempfile.TemporaryDirectory() as td:
        root=Path(td);dest=root/"out";dest.mkdir()
        stage=root/"stage";stage.mkdir()
        d=stage/"Book (1)";d.mkdir()
        md=d/"temporary.md";md.write_text("# Text\n\nOne paragraph.",encoding="utf-8")
        (d/"meta.json").write_text("{}")
        reserved=set()
        one=unique_destination(dest,Path("Hislop.pdf"),reserved)
        two=unique_destination(dest,Path("HISLOP.pdf"),reserved)
        assert one.name=="Hislop.md" and two.name=="HISLOP (2).md"
        assert publish_flat(md,stage,one)==0
        assert list(dest.iterdir())==[one]
        assert one.read_text()=="# Text\n\nOne paragraph."
        # An existing file, independent of case, will never be overwritten.
        three=unique_destination(dest,Path("hislop.docx"),set())
        assert three.name=="hislop (2).md"
        try:publish_flat(md,stage,one);raise AssertionError("overwrote existing MD")
        except FileExistsError:pass
        assert one.read_text()=="# Text\n\nOne paragraph."
        # Preserve nested images even when paths contain spaces/parentheses.
        images=d/"images";images.mkdir()
        img=images/"figure (1).png";img.write_bytes(b"fake-image")
        img2=images/"second.jpg";img2.write_bytes(b"other-image")
        md.write_text('![figure](images/figure (1).png)\n<img src="images/second.jpg" alt="a">\n![external](https://example.org/photo.png)\n![a][myimg]\n[myimg]: images/second.jpg\n',encoding="utf-8")
        p=unique_destination(dest,Path("Book name.pdf"),reserved)
        assert publish_flat(md,stage,p)==2
        assert (dest/"Book name_assets"/"images"/"figure (1).png").read_bytes()==b"fake-image"
        assert "Book%20name_assets/images/figure%20%281%29.png" in p.read_text()
        assert '<img src="Book%20name_assets/images/second.jpg"' in p.read_text()
        assert "[myimg]: Book%20name_assets/images/second.jpg" in p.read_text()
        assert "https://example.org/photo.png" in p.read_text()
        assert sorted(x.name for x in dest.iterdir())==["Book name.md","Book name_assets","Hislop.md"]
        # Rollback images if the MD target already exists; do not remove
        # previous user content.
        conflict=dest/"Conflict.md";conflict.write_text("user data")
        try:publish_flat(md,stage,conflict);raise AssertionError("overwrote MD")
        except FileExistsError:pass
        assert conflict.read_text()=="user data" and not (dest/"Conflict_assets").exists()
    print("OK: flat folder, original stems, Windows-style collisions, no sidecars, image links, exclusive publication and rollback.")

if __name__=="__main__":run()
