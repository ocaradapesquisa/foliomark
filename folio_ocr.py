"""Read a physically isolated, uncertain folio from the original page pixels.

Two agreeing confident readings, or one confident reading corroborated by
Marker, are required for direct OCR confirmation. A separate origin records
a printed sequence corroborated by isolated OCR. Never guess a printed folio from the PDF file label.
"""
from pathlib import Path
import re
import tempfile
import pymupdf
from structure_tools import source_lines,is_folio_candidate,is_full_scan
from pdf_tools import editorial_at


def number(text):
    m=re.fullmatch(r"\s*(\d{1,4})\s*",text)
    return m.group(1) if m and int(m.group(1))>0 else None


def visible_footer(page,lines):
    """Small isolated ink cluster in the page's centered bottom margin.
    Reject any overlap with existing text, crop-border ink or wide objects.
    This is a candidate only; OCR agreement is still required."""
    if not is_full_scan(page) or page.rotation:return None
    r=page.rect
    band=pymupdf.Rect(r.width*.39,r.height*.962,r.width*.61,r.height*.997)
    if any((pymupdf.Rect(l.box)&band).get_area()>.5 for l in lines):return None
    pix=page.get_pixmap(matrix=pymupdf.Matrix(2,2),clip=band,colorspace=pymupdf.csGRAY,alpha=False)
    w,h=pix.width,pix.height
    if w*h>500_000:return None
    dark=[(i%w,i//w) for i,c in enumerate(pix.samples) if c<140]
    if len(dark)<8:return None
    x0=min(x for x,y in dark);x1=max(x for x,y in dark)
    y0=min(y for x,y in dark);y1=max(y for x,y in dark)
    if x0<2 or y0<2 or x1>=w-2 or y1>=h-2:return None
    if x1-x0>w*.32 or y1-y0>h*.65:return None
    if abs((x1+x0)/2-w/2)>w*.35:return None
    return pymupdf.Rect(band.x0+x0*band.width/w,band.y0+y0*band.height/h,
                        band.x0+(x1+1)*band.width/w,band.y0+(y1+1)*band.height/h)


def bracketed_sequence(printed,i,old,origin):
    """Require two independently read neighbors on either side, never a
    propagated estimate or file-label metadata."""
    if origin!="deduzido" or not old or not old.isdecimal():return False
    n=int(old)
    def supports(j):
        label,source=printed[j]
        return source in ("lido","ocr") and label is not None and label.isdecimal() and int(label)==n+j-i
    return (any(supports(j) for j in range(max(0,i-3),i)) and
            any(supports(j) for j in range(i+1,min(len(printed),i+4))))

def review_folios(source,info,rules,run_light,run_marker,emit,stop=None,mode="precision"):
    from hybrid_ocr import render_pgm,parse_tsv,plain_text
    from ocr_assist import Region,write_crop_pdf,split_ocr_output
    report={"mode":mode,"attempted":0,"confirmed":0,"sequence_corroborated":0,"needs_review":[],"evidence":[],
            "tesseract_reads":0,"marker_batches":0}
    issues=[]
    if mode=="fast":run_marker=None
    if run_light is None and run_marker is None:return report,issues
    resolutions=((300,7),(450,8),(600,10)) if mode in ("precision","academic") else ((450,8),)
    snapshot=list(info.printed)
    states=[]
    def valid_direct(state):
        strong=state["strong"];seen=state["seen"]
        return next((v for v in set(strong) if strong.count(v)>=2 and all(x==v for x in seen)),None)
    def corroborated(state):
        old=state["old"]
        return bool(state["sequence"] and old in state["seen"] and all(v==old for v in state["seen"]) and
                    any(e["value"]==old and (e["engine"]=="Marker" or e.get("confidence",-1)>=65) for e in state["evidence"]))
    with pymupdf.open(source) as doc,tempfile.TemporaryDirectory(prefix="folio-ocr-") as td:
        root=Path(td)
        for i,page in enumerate(doc):
            if stop is not None and stop.is_set():break
            old,origin=snapshot[i]
            if origin in ("lido","ocr","ocr_sequencia") or editorial_at(i+1,rules) is not None:continue
            sequence_ok=bracketed_sequence(snapshot,i,old,origin)
            # A lone OCR read cannot directly confirm any other folio in Fast.
            if mode=="fast" and not sequence_ok:continue
            lines=source_lines(page)
            candidates=[l for l in lines if is_folio_candidate(l,page)]
            if len(candidates)>1:continue
            if candidates:
                l=candidates[0];layer_text=l.text;q=pymupdf.Rect(l.box)
            else:
                q=visible_footer(page,lines)
                if q is None:continue
                layer_text=""
            clip=pymupdf.Rect(q.x0-5,q.y0-4,q.x1+5,q.y1+4)&page.rect
            report["attempted"]+=1
            state={"i":i,"old":old,"origin":origin,"layer":layer_text,"clip":tuple(clip),
                   "seen":[],"strong":[],"evidence":[],"sequence":sequence_ok}
            states.append(state)
            if run_light:
                try:
                    # For bracketed uncertain folios, prefer the full-line
                    # recognition pass that reads tiny faded page numbers
                    # reliably. Try an alternate resolution only if the
                    # first yielded no digits; avoid a Marker startup if
                    # isolated OCR corroborates both known neighbors.
                    reads=((300,7),(450,8)) if mode=="balanced" and sequence_ok else resolutions
                    for j,(res,psm) in enumerate(reads):
                        if stop is not None and stop.is_set():break
                        if j and mode=="balanced" and state["seen"]:break
                        image=root/"folio.pgm"
                        dpi,_=render_pgm(page,clip,image,24,res)
                        lines=parse_tsv(run_light(image,root/"folio",psm,dpi))
                        report["tesseract_reads"]+=1
                        value=number(plain_text(lines))
                        conf=min((w.confidence for _,ws in lines for w in ws),default=-1)
                        if value:
                            state["seen"].append(value)
                            state["evidence"].append({"engine":"Tesseract","value":value,"confidence":round(conf,1),"dpi":dpi,"psm":psm})
                            if conf>=85:state["strong"].append(value)
                except Exception as exc:
                    issues.append(f"Page {i+1}: folio Tesseract read failed ({exc}).")
        # All folio crops share the same Marker invocation per bounded batch,
        # never one model startup per uncertain physical page.
        pending=[]
        if run_marker:
            for state in states:
                seen=state["seen"];old=state["old"]
                if valid_direct(state) or corroborated(state) or len(set(seen))>1:continue
                if old and state["origin"] in ("deduzido","ponta") and any(v!=old for v in seen):continue
                if state["strong"] or state["sequence"]:pending.append(state)
        for start in range(0,len(pending),18):
            if stop is not None and stop.is_set():break
            batch=pending[start:start+18]
            try:
                pdf=root/f"folios-{start}.pdf";out=root/f"folios-{start}-out";out.mkdir()
                write_crop_pdf(doc,[Region(x["i"],"folio",x["clip"],x["layer"],"Isolated physical folio") for x in batch],pdf)
                emit(f"OCR routing: Marker batch for {len(batch)} uncertain folio(s).")
                report["marker_batches"]+=1
                responses=split_ocr_output(run_marker(pdf,out),len(batch))
                for state,response in zip(batch,responses):
                    value=number(re.sub(r"^[#*\s]+|[*\s]+$","",response))
                    if value:
                        state["seen"].append(value)
                        state["evidence"].append({"engine":"Marker","value":value})
                        if value in state["strong"]:state["strong"].append(value)
            except Exception as exc:
                issues.append(f"Folio Marker batch failed ({exc}); numbers retained for review.")
        for state in states:
            i=state["i"];old=state["old"];origin=state["origin"];seen=state["seen"]
            found=valid_direct(state)
            report["evidence"].append({"physical":i+1,"readings":state["evidence"]})
            if found and (not old or found==old or origin=="isolado"):
                info.printed[i]=(found,"ocr");report["confirmed"]+=1
                emit(f"Page {i+1}: printed folio confirmed by local OCR: {found}.")
            elif corroborated(state):
                info.printed[i]=(old,"ocr_sequencia");report["sequence_corroborated"]+=1
                emit(f"Page {i+1}: printed folio {old} inferred from two neighbors and corroborated by isolated OCR.")
            else:
                report["needs_review"].append({"physical":i+1,"layer":state["layer"],"ocr_candidates":sorted(set(seen))})
                issues.append(f"Page {i+1}: printed folio OCR inconclusive ({', '.join(sorted(set(seen))) or 'no numeric result'}); {('existing inferred/unconfirmed folio retained: '+old) if old else 'no editorial number assigned'}.")
                emit(issues[-1])
    return report,issues
