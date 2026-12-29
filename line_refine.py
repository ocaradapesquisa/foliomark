"""Page-local OCR line review. Pixel geometry + exact local MD anchors.

A full-page OCR read is a locator, not a replacement document. A second
higher-resolution line crop examines the actual source glyphs. Lexical
changes require independent Marker agreement on that same crop; spacing
and printed punctuation can use two matching Tesseract reads. Never
replace whole paragraphs, numbers, styles, tables or hyperlinks.
"""
from dataclasses import dataclass
from collections import defaultdict
from difflib import SequenceMatcher
import re
import math
import unicodedata
import pymupdf
from quality_tools import md_tokens,seq,protected_ranges,overlaps,apply_edits
from structure_tools import source_lines,deduplicate,detect_gutter,ordered_groups


@dataclass
class Reading:
    text:str
    tokens:list
    confidence:list


@dataclass
class Difference:
    start:int
    end:int
    replacement:str
    old:str
    new:str
    confidence:float
    spacing:bool


@dataclass
class Candidate:
    page:int
    box:tuple
    source:str
    full:Reading
    first_diffs:list
    score:int
    probe:bool=False


def reading(words):
    text=" ".join(w.text for w in words)
    tokens=md_tokens(text); bounds=[];pos=0
    for w in words:
        bounds.append((pos,pos+len(w.text),w.confidence))
        pos+=len(w.text)+1
    confidence=[min((v for a,b,v in bounds if a<t.end and b>t.start),default=-1) for t in tokens]
    return Reading(text,tokens,confidence)


def text_reading(text):
    ts=md_tokens(text)
    return Reading(text,ts,[100.0]*len(ts))


def letter_key(text):
    return "".join(c.casefold() for c in text if c.isalpha())


def differences(source,other,min_conf=0):
    """Find small changes within a substantially matching original line.
    Accept line-edge changes only when the complete original line anchors.
    No insertion/deletion-only changes, numeric edits or accent normalizing."""
    original=md_tokens(source);a=seq(original);b=seq(other.tokens)
    if min(len(a),len(b))<3:return []
    if [t for t in a if any(c.isdigit() for c in t)]!=[t for t in b if any(c.isdigit() for c in t)]:return []
    ops=SequenceMatcher(None,a,b,autojunk=False).get_opcodes()
    equal=sum(j-i for kind,i,j,k,l in ops if kind=="equal")
    if equal<max(2,math.ceil(max(len(a),len(b))*.47)):return []
    if any(kind in ("insert","delete") for kind,*_ in ops):return []
    output=[]
    for kind,i,j,k,l in ops:
        if kind!="replace":continue
        if not (1<=j-i<=3 and 1<=l-k<=3):continue
        old=" ".join(t.text for t in original[i:j]);new=" ".join(t.text for t in other.tokens[k:l])
        conf=min(other.confidence[k:l],default=-1)
        replacement=other.text[other.tokens[k].start:other.tokens[l-1].end]
        if conf<min_conf or not all(re.fullmatch(r"[^\W\d_]+(?:['’][^\W\d_]+)*",t.text) for t in original[i:j]+other.tokens[k:l]):continue
        if not re.fullmatch(r"[^\W\d_]+(?:[ '\-’][^\W\d_]+)*",replacement):continue
        # The MD style wrappers and surrounding punctuation must not change.
        # Pure spacing/hyphen differences have identical visible letters.
        spacing=letter_key(old)==letter_key(replacement)
        # Do not automatically transliterate accented names or ligatures.
        # Such differences can be meaningful in multilingual source material.
        def marks(t):
            return sum(unicodedata.combining(c)!=0 for c in unicodedata.normalize("NFD",t))+sum(c in "æÆœŒß" for c in t)
        if marks(old)>marks(replacement):continue
        if not spacing and len(letter_key(old))+len(letter_key(replacement))<4:continue
        # A full line match is not permission to replace unrelated words.
        # Marker must agree even on short or plausible alternative readings.
        sim=SequenceMatcher(None,letter_key(old),letter_key(new),autojunk=False).ratio()
        if not spacing and sim<(.25 if equal>=5 else .35):continue
        output.append(Difference(i,j,replacement,old,new,conf,spacing))
    return output


def anchor(body,source):
    """Find one complete, unique source line, independent of wrapping/styles."""
    tokens=md_tokens(body);needle=seq(md_tokens(source));keys=seq(tokens)
    if len(needle)<3:return None
    hits=[i for i,k in enumerate(keys) if k==needle[0] and keys[i:i+len(needle)]==needle]
    if len(hits)!=1:return None
    i=hits[0]
    return tokens[i:i+len(needle)]


def safe_edit(body,tokens,diff):
    section=tokens[diff.start:diff.end]
    if not section:return None
    a,b=section[0].start,section[-1].end
    raw=body[a:b]
    # Keep all style tags, line breaks, Markdown syntax, and punctuation.
    # A local word can be changed inside its existing emphasis delimiters.
    if overlaps(a,b,protected_ranges(body)):return None
    if not re.fullmatch(r"[^\W\d_]+(?:[ '\-’][^\W\d_]+)*",raw):return None
    if letter_key(raw)!=letter_key(diff.old):return None
    # Two engines can share the same segmentation mistake. Never erase a
    # source word boundary merely because OCR joins the same letters.
    # The separate source-confirmed hyphen repair can still restore a
    # compound when the original document provides independent evidence.
    if diff.spacing and len(raw.split())>len(diff.replacement.split()):return None
    if raw==diff.replacement:return None
    return a,b,diff.replacement


def locate_source(page,words,source,dpi):
    """Map an independent OCR line back to one physically overlapping source
    line. Overlap on BOTH axes avoids mixing adjacent columns."""
    if not words:return None
    scale=dpi/72
    q=pymupdf.Rect(min(w.x for w in words)/scale,min(w.y for w in words)/scale,
                   max(w.x+w.width for w in words)/scale,max(w.y+w.height for w in words)/scale)
    matches=[]
    for l in source:
        r=pymupdf.Rect(l.box)
        if r.width<=0 or r.height<=0:continue
        ov=r&q
        if ov.is_empty:continue
        v=ov.height/max(.01,min(r.height,q.height))
        h=ov.width/max(.01,min(r.width,q.width))
        wr=min(r.width,q.width)/max(r.width,q.width)
        if v<.55 or h<.67 or wr<.63:continue
        matches.append((v*h*wr,l,q))
    if not matches:return None
    matches.sort(key=lambda t:t[0],reverse=True)
    if len(matches)>1 and matches[1][0]>=matches[0][0]*.86:return None
    _,l,q=matches[0]
    return l,q


def discover(page,body,ocr_lines,dpi,structural=False,limit=6,stop=None,probe=False):
    if page.rotation:return []
    source,_,_=deduplicate(source_lines(page))
    seen=set();out=[]
    for _,words in ocr_lines:
        if stop is not None and stop.is_set():break
        if len(words)<2:continue
        hit=locate_source(page,words,source,dpi)
        if hit is None:continue
        line,q=hit
        if id(line) in seen:continue
        read=reading(words)
        if len(read.tokens)<3:continue
        ds=differences(line.text,read,min_conf=45)
        if not ds:continue
        tokens=anchor(body,line.text)
        if tokens is None or not any(safe_edit(body,tokens,d) for d in ds):continue
        # A full source line plus a small padding without encroaching into
        # a neighboring line. Use geometry from the OCR itself to correct
        # inaccurate layer boxes; preserve visible glyphs at both edges.
        r=pymupdf.Rect(line.box)|q
        p=pymupdf.Rect(r.x0-2,r.y0-.8,r.x1+2,r.y1+.8)&page.rect
        if p.height>line.size*2.3 or p.width<8:continue
        # Prioritize recovered structural pages, lists, multi-word glyph
        # splits and higher-confidence discrepancies. Bound total OCR cost.
        score=(10 if structural else 0)+(4 if re.match(r"^\s*\d+[.)]",line.text) else 0)
        score+=max(1,round(max(d.confidence for d in ds)/20))
        if any(d.end-d.start>1 for d in ds):score+=3
        # References, names, and capitalized source terms get a small
        # priority boost, never a lower evidentiary threshold.
        if any(not d.spacing and any(w[:1].isupper() and len(w)>3 for w in d.old.split()) for d in ds):score+=2
        out.append(Candidate(page.number,tuple(p),line.text,read,ds,score,probe))
        seen.add(id(line))
    return sorted(out,key=lambda c:(-c.score,c.box[1],c.box[0]))[:limit]


def same_edit(a,b):
    return (a.start,a.end,a.replacement.casefold())==(b.start,b.end,b.replacement.casefold())


def refine(doc,bodies,candidates,run_light,run_marker,root,emit,stop=None,
           strategy="precision",legacy_candidates=None):
    """Collect bounded local evidence and submit a single raster-only Marker
    batch for contextual lines AND eligible legacy whole-page checks.
    Balanced reuses strong full-resolution first reads; weak/probe evidence
    needs a new crop. No source words are joined on OCR agreement alone.
    """
    from hybrid_ocr import render_pgm,parse_tsv
    from ocr_assist import Region,write_crop_pdf,split_ocr_output,fallback_word
    report={"candidates":len(candidates),"tesseract_line_reads":0,"marker_line_reads":0,
            "reused_full_page_reads":0,"marker_batches":0,"legacy_pages":0,
            "accepted_spacing":0,"accepted_consensus":0,"accepted_legacy":0,"review":0}
    reviews=defaultdict(set);handled=defaultdict(set);changes=[];pending=[]
    balanced=strategy=="balanced"
    # Keep the prior document-level cap; Balanced spends at most 12
    # additional Tesseract crops. Small image-only line batches cost
    # much less than reloading Marker; allow 24 lines in Balanced.
    marker_limit=24 if balanced else 18
    selected=sorted(candidates,key=lambda c:(-c.score,c.page,c.box[1]))[:32]
    # Every localized candidate is routed to contextual evidence, even when
    # ranked out of budget. Do not bypass it with a weaker legacy check.
    for c in candidates:
        reviews[c.page].update((d.old,d.new) for d in c.first_diffs)
        handled[c.page].update((d.old,d.new) for d in c.first_diffs)
    def read_crop(c):
        if balanced and report["tesseract_line_reads"]>=12:return []
        try:
            image=root/"line.pgm"
            dpi,_=render_pgm(doc[c.page],c.box,image,20,400)
            report["tesseract_line_reads"]+=1
            raw=parse_tsv(run_light(image,root/"line",7,dpi))
            words=[w for _,ws in raw for w in ws]
            ds=differences(c.source,reading(words),min_conf=58)
            if ds:emit(f"Page {c.page+1}: contextual Tesseract crop - "+", ".join(f"{d.old!r} / {d.replacement!r} ({d.confidence:.0f})" for d in ds[:3]))
            return ds
        except Exception as exc:
            emit(f"Page {c.page+1}: contextual OCR failed: {exc}")
            return []
    for c in selected:
        if stop is not None and stop.is_set():break
        tokens=anchor(bodies[c.page],c.source)
        if tokens is None:continue
        safe_first=[d for d in c.first_diffs if safe_edit(bodies[c.page],tokens,d) is not None]
        if not safe_first:continue
        if run_marker is not None and len(pending)>=marker_limit and not any(d.spacing for d in safe_first):continue
        # Reuse full-page Tesseract evidence only if it was an original
        # high-resolution audit, not a low-resolution probe. Marker must
        # still agree on the independently rendered physical line crop.
        direct=balanced and not c.probe and run_marker is not None and all(not d.spacing and d.confidence>=85 for d in safe_first)
        if direct:
            ds=safe_first
        else:
            if balanced and run_marker is None and not any(d.spacing for d in safe_first):continue
            ds=read_crop(c)
        if not ds:continue
        good=[];need=[]
        for d in ds:
            handled[c.page].add((d.old,d.new))
            reviews[c.page].add((d.old,d.new))
            if safe_edit(bodies[c.page],tokens,d) is None:continue
            if d.spacing and not direct and not c.probe and d.confidence>=85 and any(same_edit(d,f) and f.confidence>=85 for f in c.first_diffs):
                good.append(d)
            else:need.append(d)
        # Do not modify the source anchor before processing possible
        # lexical edits on the same line; combine all verified edits.
        if need and run_marker is not None and len(pending)<marker_limit:
            pending.append((c,need,good,direct))
            if direct:report["reused_full_page_reads"]+=1
        elif good:
            edits=[safe_edit(bodies[c.page],tokens,d) for d in good]
            bodies[c.page]=apply_edits(bodies[c.page],[e for e in edits if e is not None])
            for d in good:
                report["accepted_spacing"]+=1
                changes.append({"page":c.page+1,"kind":"line spacing","method":"Tesseract two contextual readings","before":d.old,"after":d.replacement})
                reviews[c.page].discard((d.old,d.new))
                emit(f"Page {c.page+1}: contextual spacing accepted {d.old!r} -> {d.replacement!r}.")
    legacy={};remaining=12
    for i,words in (legacy_candidates or {}).items():
        if remaining<=0 or len(legacy)>=6:break
        eligible=[v for v in words if v not in handled[i]]
        if not eligible:continue
        legacy[i]=eligible[:min(3,remaining)];remaining-=len(legacy[i])
    if (pending or legacy) and run_marker is not None and not (stop is not None and stop.is_set()):
        try:
            pdf=root/"context-lines.pdf";out=root/"context-lines-out";out.mkdir()
            regs=[Region(c.page,"line",c.box,c.source,"Contextual OCR evidence") for c,_,_,_ in pending]
            regs.extend(Region(i,"scan",tuple(doc[i].rect),"","Independent legacy word evidence") for i in legacy)
            write_crop_pdf(doc,regs,pdf)
            emit(f"OCR routing: one Marker consensus batch: {len(pending)} isolated source line(s), {len(legacy)} source page(s).")
            report["marker_batches"]+=1
            decoded=split_ocr_output(run_marker(pdf,out),len(regs))
            report["marker_line_reads"]=len(pending)
            report["legacy_pages"]=len(legacy)
        except Exception as exc:
            emit(f"Marker contextual OCR failed: {exc}; original text retained for review.")
        else:
            for (c,ds,good,direct),recognized in zip(pending,decoded[:len(pending)]):
                if stop is not None and stop.is_set():break
                tokens=anchor(bodies[c.page],c.source)
                if tokens is None:continue
                confirmed=differences(c.source,text_reading(recognized))
                if direct and any(safe_edit(bodies[c.page],tokens,m) is not None and not any(same_edit(d,m) for d in ds) for m in confirmed):
                    # Marker saw a plausible different reading. A fresh
                    # localized Tesseract read may corroborate it without a
                    # second costly Marker invocation. Never accept a
                    # contradiction based on Marker alone.
                    retry=read_crop(c)
                    ds=ds+[d for d in retry if not any(same_edit(d,f) for f in ds) and any(same_edit(d,m) for m in confirmed)]
                edits=[];applied=[]
                for d,method in [(d,"Tesseract + Marker line crop consensus") for d in ds if any(same_edit(d,m) for m in confirmed)]+[(d,"Tesseract two contextual readings") for d in good]:
                    e=safe_edit(bodies[c.page],tokens,d)
                    if e is None or any(e[0]<prior[1] and prior[0]<e[1] for prior in edits):continue
                    edits.append(e);applied.append((d,method))
                bodies[c.page]=apply_edits(bodies[c.page],edits)
                for d,method in applied:
                    report["accepted_spacing" if method.startswith("Tesseract two") else "accepted_consensus"]+=1
                    reviews[c.page].discard((d.old,d.new))
                    changes.append({"page":c.page+1,"kind":"contextual line","method":method,"before":d.old,"after":d.replacement})
                    emit(f"Page {c.page+1}: contextual OCR accepted {d.old!r} -> {d.replacement!r} ({method}).")
            for i,md in zip(legacy,decoded[len(pending):]):
                if stop is not None and stop.is_set():break
                for old,expected in legacy[i]:
                    reg=Region(i,"word",tuple(doc[i].rect),old,"Independent OCR consensus")
                    new,change=fallback_word(bodies[i],reg,md)
                    if change and change["after"]==expected:
                        bodies[i]=new
                        report["accepted_legacy"]+=1
                        changes.append({"page":i+1,"kind":"word","method":"Tesseract + Marker consensus","before":old,"after":expected})
                        emit(f"Page {i+1}: two-engine agreement accepted {old!r} -> {expected!r}.")
                    else:reviews[i].add((old,expected))
    report["review"]=sum(map(len,reviews.values()))
    return report,changes,reviews,handled


def known_hyphens(doc):
    """Compounds printed WITH hyphens elsewhere in the provided PDF."""
    return {m.group().casefold() for page in doc for l in source_lines(page)
            for m in re.finditer(r"[^\W\d_]+-[^\W\d_]+",l.text)}


def restore_known_hyphens(page,body,vocab):
    """Restore a line-break hyphen only if the identical compound occurs
    unbroken elsewhere in source, the next physical line belongs to the
    same column, and surrounding Markdown text uniquely matches."""
    if page.rotation:return body,[]
    source,_,_=deduplicate(source_lines(page));gutter=detect_gutter(source,page)
    tokens=md_tokens(body);keys=seq(tokens);protected=protected_ranges(body)
    edits=[];changes=[]
    for group in ordered_groups(source,gutter,page):
        for a,b in zip(group,group[1:]):
            m=re.search(r"([^\W\d_]+)-\s*$",a.text);n=re.match(r"\s*([^\W\d_]+)",b.text)
            if not m or not n or b.mid-a.mid>max(a.size,b.size)*2.2:continue
            start,end=m[1],n[1];compound=start+"-"+end
            if compound.casefold() not in vocab:continue
            left=seq(md_tokens(a.text[:m.start()]))[-3:]
            right=seq(md_tokens(b.text[n.end():]))[:3]
            if len(left)<2 or len(right)<1:continue
            joined=(start+end).casefold()
            found=[i for i,t in enumerate(tokens) if t.k==joined and keys[max(0,i-len(left)):i]==left and keys[i+1:i+1+len(right)]==right]
            if len(found)!=1:continue
            t=tokens[found[0]]
            raw=body[t.start:t.end]
            if raw!=t.text or overlaps(t.start,t.end,protected):continue
            if t.start in [e[0] for e in edits]:continue
            replacement=raw[:len(start)]+"-"+raw[len(start):]
            edits.append((t.start,t.end,replacement))
            changes.append({"before":raw,"after":replacement,"kind":"source-confirmed hyphen"})
    return apply_edits(body,edits),changes
