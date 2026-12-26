"""Local PyMuPDF family conversion. Geometry-based preparation adapted from supplied script."""
import argparse, os, re
from pathlib import Path
import pymupdf
from structure_tools import analyze as analyze_structure, render as render_structure
from pdf_tools import ordered_text
from layout_tools import analyze_layout, edge_plan, safe_gutter, miolo, apagar, hifens_duvidosos, PALAVRA, restore_opening_titles

def markdown_function():
    try:
        import pymupdf4llm
        fn=getattr(pymupdf4llm,"to_markdown",None)
        if callable(fn):return fn
    except ImportError:
        pass
    fn=getattr(pymupdf,"to_markdown",None)
    if callable(fn):return fn
    raise RuntimeError("Install PyMuPDF 2.x and pymupdf4llm==2.3 in the interface environment.")

def convert_chunks(doc,fn,args,output):
    pages,headers,footers,folios=analyze_layout(doc)
    vocabulario={h.lower() for p in pages for t in p.textos for h in re.findall(rf"{PALAVRA}-{PALAVRA}",t)}
    # bounded batches to limit memory; original source never gets modified.
    for start in range(0,len(doc),24):
        end=min(start+24,len(doc))
        with pymupdf.open() as clean:
            owners=[]; kept={}; structural={}
            for i in range(start,end):
                p=pages[i]
                top,bottom=edge_plan(p,headers[i],footers[i],folios[i])
                if not p.linhas:
                    print(f"WARNING: Page {i+1} has no text layer; selective OCR or Marker may be required.",flush=True)
                    continue
                gutter=safe_gutter(p,top|bottom)
                plan=analyze_structure(doc[i],p,gutter)
                if plan.reason and (args.no_images or plan.scan):
                    text=render_structure(doc[i],plan,p,top,bottom,args.headers,args.footers)
                    if text.strip():
                        if not args.no_images:
                            # A scanned page is one original image; save it once.
                            image_path=f"layout-page-{i+1:05d}.png"
                            doc[i].get_pixmap(matrix=pymupdf.Matrix(1.5,1.5),alpha=False).save(image_path)
                            text+="\n\n![]("+image_path+")"
                        structural[i]=text
                        print(f"Page {i+1}: structural recovery — {plan.reason}; {plan.removed} overlapping line(s) removed.",flush=True)
                        if plan.toc_artifacts:
                            print(f"Page {i+1}: discarded {len(plan.toc_artifacts)} isolated dot-leader debris glyph(s).",flush=True)
                        if plan.ambiguous:
                            print(f"WARNING: Page {i+1}: {plan.ambiguous} overlapping line(s) had alternate readings; first layer retained for OCR review.",flush=True)
                        continue
                if gutter is not None and not args.no_images:
                    # Avoid duplicating full-page scan images across redacted column copies.
                    print(f"WARNING: Page {i+1}: column splitting disabled to avoid duplicate images; verify order.",flush=True)
                    gutter=None
                remove=(set() if args.headers else top)|(set() if args.footers else bottom)
                if gutter is not None:
                    # Edge content belongs to physical page, not either copied column.
                    keep_top=[p.textos[j] for j in sorted(top) if j not in remove]
                    keep_bottom=[p.textos[j] for j in sorted(bottom-top) if j not in remove]
                    kept[i]=(keep_top,keep_bottom)
                    remove |= top|bottom
                    bounds=[[pymupdf.Rect(gutter,0,p.larg,p.alt)],[pymupdf.Rect(0,0,gutter,p.alt)]]
                else:
                    bounds=[[]]
                zones=miolo([w for j in remove for w in p.linhas[j]])
                for side in bounds:
                    clean.insert_pdf(doc,from_page=i,to_page=i)
                    apagar(clean[-1],zones+side)
                    owners.append(i)
            by_page={}
            if owners:
                options={"page_chunks":True,"use_ocr":False,"show_progress":False,
                         "write_images":not args.no_images,"header":True,"footer":True}
                if not args.no_images:
                    image_path=f"images-{start+1:05d}"
                    Path(image_path).mkdir(exist_ok=True)
                    options["image_path"]=image_path
                blocks=fn(clean,**options)
                if not isinstance(blocks,list) or len(blocks)!=len(owners):
                    raise RuntimeError("PyMuPDF4LLM returned an unexpected number of blocks; check the library version.")
                for i,block in zip(owners,blocks):
                    if not isinstance(block,dict) or not isinstance(block.get("text"),str):
                        raise RuntimeError("Invalid Markdown block.")
                    by_page.setdefault(i,[]).append(block["text"].strip())
            for i in range(start,end):
                parts=[structural[i]] if i in structural else [s for s in by_page.get(i,[]) if s]
                text=parts[0] if parts else ""
                for part in parts[1:]:
                    continues=not re.search(r"[.!?:”\"*]\s*$",text) and re.match(r"[a-zà-ÿ(“]",part)
                    text+=(" " if continues else "\n\n")+part
                if i in kept:
                    before,after=kept[i]
                    text="\n\n".join([*before,text,*after])
                if text.strip() and i not in structural:
                    text,restored=restore_opening_titles(text,pages[i])
                    if restored:print(f"Page {i+1}: {restored} source opening title(s) restored.",flush=True)
                if not text.strip():
                    text="> Page has no extracted text. Check the PDF."
                    print(f"WARNING: Page {i+1} has no extracted text; blank page or OCR may be needed.",flush=True)
                hifens=hifens_duvidosos(pages[i],text,vocabulario)
                if hifens:print(f"WARNING: Page {i+1}, hyphens to verify: "+", ".join(hifens[:12]),flush=True)
                output.write("\n\n{"+str(i)+"}"+"-"*48+"\n\n"+text+"\n")
                output.flush()
                print(f"Page {i+1}/{len(doc)} completed.",flush=True)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("engine",choices=("pymupdf4llm","columns"))
    parser.add_argument("source",type=Path)
    parser.add_argument("destination",type=Path)
    parser.add_argument("--no-images",action="store_true")
    parser.add_argument("--headers",action="store_true")
    parser.add_argument("--footers",action="store_true")
    args=parser.parse_args()
    source=args.source.resolve()
    dest=args.destination.resolve()/source.stem
    dest.mkdir(parents=True,exist_ok=False)
    os.chdir(dest)
    with pymupdf.open(source) as doc, open(dest/(source.stem+".md"),"w",encoding="utf-8") as output:
        if doc.needs_pass:raise ValueError("Password-protected PDF.")
        if args.engine=="pymupdf4llm":
            convert_chunks(doc,markdown_function(),args,output)
        else:
            pages,headers,footers,folios=analyze_layout(doc)
            for i,page in enumerate(doc):
                top,bottom=edge_plan(pages[i],headers[i],footers[i],folios[i])
                remove=(set() if args.headers else top)|(set() if args.footers else bottom)
                with pymupdf.open() as clean:
                    clean.insert_pdf(doc,from_page=i,to_page=i)
                    apagar(clean[0],miolo([w for j in remove for w in pages[i].linhas[j]]))
                    text,_=ordered_text(clean[0])
                if not text.strip():
                    text="> Page has no extracted text."
                    print(f"WARNING: Page {i+1} has no text layer; this motor does not perform OCR.",flush=True)
                output.write("\n\n{"+str(i)+"}"+"-"*48+"\n\n"+text+"\n")
                output.flush()
                print(f"Page {i+1}/{len(doc)} completed.",flush=True)
if __name__=="__main__":
    main()
