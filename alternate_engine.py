"""Local PyMuPDF family conversion. Geometry-based preparation adapted from supplied script."""
import argparse, json, os, re
from collections import Counter
from time import perf_counter
from pathlib import Path
import pymupdf
from structure_tools import analyze as analyze_structure, render as render_structure
from pdf_tools import ordered_text
from layout_tools import analyze_layout, edge_plan, safe_gutter, miolo, apagar, hifens_duvidosos, PALAVRA, restore_opening_titles
from layout_policy import normalize_mode, layout_switch, choose_layout, correspondence, needs_retry, prefer_retry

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
    requested=normalize_mode(getattr(args,"layout_mode","full"))
    effective=requested
    switch=layout_switch()
    if switch is None and requested=="geometry":
        raise RuntimeError("This PDF runtime does not support disabling neural layout. Select Full (neural) or use PyMuPDF 2.x.")
    if switch is None and requested=="adaptive":
        effective="full"
        print("WARNING: Layout switch unavailable; preserving the existing engine default.",flush=True)
    print(f"PDF layout mode: {requested} (effective: {effective}).",flush=True)
    timings=Counter(); route_counts=Counter(); retry_counts=Counter(); route_reasons=Counter()
    t0=perf_counter()
    pages,headers,footers,folios=analyze_layout(doc)
    timings["source geometry"]+=perf_counter()-t0
    vocabulario={h.lower() for p in pages for t in p.textos for h in re.findall(rf"{PALAVRA}-{PALAVRA}",t)}
    # bounded batches to limit memory; original source never gets modified.
    for start in range(0,len(doc),24):
        end=min(start+24,len(doc))
        with pymupdf.open() as clean:
            owners=[]; routes=[]; kept={}; structural={}; final_routes={}
            t0=perf_counter()
            for i in range(start,end):
                p=pages[i]
                top,bottom=edge_plan(p,headers[i],footers[i],folios[i])
                if not p.linhas:
                    print(f"WARNING: Page {i+1} has no text layer; selective OCR or Marker may be required.",flush=True)
                    final_routes[i]="no_text"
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
                        final_routes[i]="structure"
                        print(f"Page {i+1}: structural recovery - {plan.reason}; {plan.removed} overlapping line(s) removed.",flush=True)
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
                route=effective
                if effective=="adaptive":
                    route,reason=choose_layout(doc[i],p,plan,top|bottom,gutter,args.no_images)
                    route_reasons[reason]+=1
                final_routes[i]=route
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
                    owners.append(i);routes.append(route)
            timings["page preparation"]+=perf_counter()-t0
            by_page={}
            if owners:
                options={"page_chunks":True,"use_ocr":False,"show_progress":False,
                         "write_images":not args.no_images,"header":True,"footer":True}
                if not args.no_images:
                    image_path=f"images-{start+1:05d}"
                    Path(image_path).mkdir(exist_ok=True)
                    options["image_path"]=image_path
                mapped={}
                def run_mode(route,indices,retry=False):
                    if not indices:return {}
                    label=("neural retry" if retry else "geometry Markdown" if route=="geometry" else "neural Markdown")
                    if switch is not None:
                        switch(route=="full")
                    # Legacy/full stubs and all-page calls keep the old API shape.
                    call_options=dict(options)
                    if indices!=list(range(len(owners))):
                        call_options["pages"]=indices
                    print(f"PDF batch {start+1}-{end}: {label}, {len(indices)} prepared page(s).",flush=True)
                    t1=perf_counter()
                    blocks=fn(clean,**call_options)
                    timings[label]+=perf_counter()-t1
                    if not isinstance(blocks,list) or len(blocks)!=len(indices):
                        raise RuntimeError("PyMuPDF4LLM returned an unexpected number of blocks; check the library version.")
                    result={}
                    for index,block in zip(indices,blocks):
                        if not isinstance(block,dict) or not isinstance(block.get("text"),str):
                            raise RuntimeError("Invalid Markdown block.")
                        metadata=block.get("metadata") or {}
                        returned=metadata.get("page_number")
                        if isinstance(returned,int) and returned!=index+1:
                            raise RuntimeError("Markdown chunk page identity differs from requested physical order.")
                        result[index]=block["text"].strip()
                    return result
                fast_indices=[i for i,route in enumerate(routes) if route=="geometry"]
                full_indices=[i for i,route in enumerate(routes) if route=="full"]
                try:
                    mapped.update(run_mode("geometry",fast_indices))
                except Exception as exc:
                    if effective!="adaptive":raise
                    print(f"WARNING: Geometry layout failed ({exc}); retrying these pages using full layout.",flush=True)
                    for index in fast_indices:final_routes[owners[index]]="full"
                    full_indices=sorted(full_indices+fast_indices)
                    retry_counts["geometry_error"]+=len(fast_indices)
                    fast_indices=[]
                if effective=="adaptive" and fast_indices:
                    t1=perf_counter()
                    scores={};retry=[]
                    for index in fast_indices:
                        ref=clean[index].get_text(sort=True)
                        score=correspondence(ref,mapped[index]);scores[index]=(ref,score)
                        if needs_retry(score):
                            retry.append(index)
                    timings["routing validation"]+=perf_counter()-t1
                    # Batch risk pages with other neural pages to avoid another
                    # model pass when possible. Preserve original physical mapping.
                    retry_set=set(retry)
                    try:
                        neural=run_mode("full",sorted(full_indices+retry),retry=bool(retry and not full_indices))
                    except Exception as exc:
                        if not retry:raise
                        # Optional retries must not invalidate usable primary
                        # output, but required complex pages still need a result.
                        print(f"WARNING: Optional neural retry failed ({exc}); preserving geometry candidates.",flush=True)
                        retry_counts["failed"]+=len(retry)
                        retry_counts["attempted"]+=len(retry)
                        retry_set.clear()
                        neural=run_mode("full",full_indices)
                    t1=perf_counter()
                    for index,text in neural.items():
                        physical=owners[index]
                        if index in retry_set:
                            retry_counts["attempted"]+=1
                            ref,prior=scores[index]
                            new=correspondence(ref,text)
                            if prefer_retry(prior,new):
                                mapped[index]=text
                                final_routes[physical]="full"
                                retry_counts["accepted"]+=1
                                print(f"Page {physical+1}: adaptive neural retry accepted (token order {prior[1]:.1%} to {new[1]:.1%}).",flush=True)
                            else:
                                retry_counts["retained_geometry"]+=1
                                print(f"WARNING: Page {physical+1}: neural retry did not improve correspondence; geometry kept for review.",flush=True)
                        else:
                            mapped[index]=text
                    timings["routing validation"]+=perf_counter()-t1
                else:
                    mapped.update(run_mode("full",full_indices))
                # A forced geometry mode is a benchmark, not an automatic
                # neural fallback. Existing post-conversion validation still runs.
                for index,physical in enumerate(owners):
                    by_page.setdefault(physical,[]).append(mapped[index])
            t0=perf_counter()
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
                route_counts[final_routes[i]]+=1
                print(f"Page {i+1}/{len(doc)} completed.",flush=True)
            timings["Markdown assembly"]+=perf_counter()-t0
    report={"requested":requested,"effective":effective,
            "geometry_pages":route_counts["geometry"],"neural_pages":route_counts["full"],
            "structural_pages":route_counts["structure"],"no_text_pages":route_counts["no_text"],
            "retry_attempted":retry_counts["attempted"],"retry_accepted":retry_counts["accepted"],
            "geometry_error_fallback":retry_counts["geometry_error"],
            "retry_failed":retry_counts["failed"],
            "routing_reasons":dict(route_reasons),
            "seconds":{stage:round(seconds,3) for stage,seconds in timings.items()}}
    print("PDF layout summary: "+", ".join(f"{n} {key}" for key,n in route_counts.items())+
          f"; {retry_counts['attempted']} neural retry candidate(s).",flush=True)
    if route_reasons:
        print("PDF adaptive reasons: "+"; ".join(f"{n} {reason}" for reason,n in route_reasons.most_common()),flush=True)
    print("PDF worker timing: "+" | ".join(f"{key}: {value:.2f}s" for key,value in timings.items()),flush=True)
    print("PDF layout report: "+json.dumps(report,ensure_ascii=False,separators=(",",":")),flush=True)
    return report

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("engine",choices=("pymupdf4llm","columns"))
    parser.add_argument("source",type=Path)
    parser.add_argument("destination",type=Path)
    parser.add_argument("--no-images",action="store_true")
    parser.add_argument("--headers",action="store_true")
    parser.add_argument("--footers",action="store_true")
    parser.add_argument("--layout-mode",choices=("adaptive","geometry","full"),default="full")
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
