"""Light, local OCR evidence. Tesseract reads page pixels, not the hidden
PDF text layer. Existing Markdown layout is never replaced by whole-page
OCR when meaningful text exists. Marker is a fallback for rejected regions.
No additional Python packages and no network/API calls.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
import csv
import io
import os
import re
import shutil
import tempfile
import unicodedata

import pymupdf
from pdf_tools import MARKERS
from runtime_paths import app_dir
from quality_tools import md_tokens, seq, protected_ranges, overlaps
from ocr_assist import (Region, plan_regions, heading_replacement, word_replacement,
                        upper_ratio, anomalies, valid_scan, assist_document,
                        fallback_word, write_crop_pdf, split_ocr_output)

def find_tesseract():
    name="tesseract.exe" if os.name=="nt" else "tesseract"
    here=app_dir()
    paths=[here/"Tesseract-OCR"/name,here/"tesseract"/name]
    if os.name=="nt":
        for key in ("ProgramFiles","ProgramFiles(x86)","LOCALAPPDATA"):
            if os.getenv(key):
                paths.extend([Path(os.environ[key])/"Tesseract-OCR"/name,
                              Path(os.environ[key])/"Programs"/"Tesseract-OCR"/name])
    path=shutil.which(name)
    if path:paths.append(Path(path))
    return next((str(p) for p in paths if p.is_file()),"")

@dataclass
class OcrWord:
    text:str
    confidence:float
    x:int
    y:int
    width:int
    height:int

def parse_tsv(text):
    lines={}
    for row in csv.DictReader(io.StringIO(text),delimiter="\t",quoting=csv.QUOTE_NONE):
        if row.get("level")!="5" or not (row.get("text") or "").strip():continue
        try:
            key=tuple(int(row[x]) for x in ("page_num","block_num","par_num","line_num"))
            word=OcrWord(row["text"].strip(),float(row["conf"]),int(row["left"]),
                         int(row["top"]),int(row["width"]),int(row["height"]))
        except (TypeError,ValueError,KeyError):continue
        lines.setdefault(key,[]).append(word)
    return list(lines.items())

def plain_text(lines):
    out=[]
    previous=None
    for key,words in lines:
        if previous is not None and previous[:3]!=key[:3]:out.append("")
        out.append(" ".join(w.text for w in words));previous=key
    return "\n".join(out)

def render_pgm(page,box,path,margin=0,dpi=300):
    """Grayscale source raster with an optional white border, using only PyMuPDF."""
    q=pymupdf.Rect(box)&page.rect
    if q.is_empty or q.width<2 or q.height<2:raise ValueError("Empty OCR region")
    # Avoid excessive memory for oversized engineering/printing pages.
    dpi=max(72,min(dpi,int(72*4500/max(q.width,q.height))))
    pix=page.get_pixmap(dpi=dpi,clip=q,colorspace=pymupdf.csGRAY,alpha=False)
    w,h=pix.width,pix.height
    if w*h>22_000_000:raise ValueError("OCR raster exceeds safety limit")
    blank=b"\xff"*(w+2*margin);side=b"\xff"*margin
    samples=pix.samples
    with Path(path).open("wb") as f:
        f.write(f"P5\n{w+2*margin} {h+2*margin}\n255\n".encode("ascii"))
        f.write(blank*margin)
        if not margin:f.write(samples)
        else:
            for y in range(h):f.write(side+samples[y*w:(y+1)*w]+side)
            f.write(blank*margin)
    return dpi,h+2*margin

def page_profile(page):
    """Distinguish native text from an image with an OCR layer.
    Image-coverage and invisible-glyph checks are signals, not accuracy claims."""
    area=max(1,page.rect.get_area())
    try:
        coverage=max(((pymupdf.Rect(i["bbox"])&page.rect).get_area()/area
                      for i in page.get_image_info()),default=0)
    except Exception:coverage=0
    try:
        spans=page.get_texttrace()
        counts=[(len(s.get("chars",())),s.get("type")==3 or s.get("opacity",1)<=.01) for s in spans]
        hidden=sum(n for n,h in counts if h)/max(1,sum(n for n,h in counts))
    except Exception:hidden=0
    if coverage>=.70 or hidden>=.5:return "scan/text layer",coverage,hidden
    return "native/mixed",coverage,hidden

def assemble(text,matches,bodies):
    out=[text[:matches[0].start()]]
    for m,b in zip(matches,bodies):out.extend((m.group(),b))
    return "".join(out)

def region_evidence(page,reg,call,root):
    image=root/"region.pgm"
    dpi,_=render_pgm(page,reg.box,image,20 if reg.kind!="scan" else 0)
    psm=7 if reg.kind!="scan" else (4 if pymupdf.Rect(reg.box).width<page.rect.width*.8 else 3)
    lines=parse_tsv(call(image,root/"ocr",psm,dpi))
    conf=[w.confidence for _,words in lines for w in words]
    return plain_text(lines),min(conf) if conf else -1, sum(conf)/len(conf) if conf else -1

def line_tokens(words):
    tokens=[]; conf=[]; origins=[]
    for w in words:
        t=md_tokens(w.text)
        tokens.extend(t);conf.extend([w.confidence]*len(t));origins.extend([w]*len(t))
    return tokens,conf,origins

def full_page_differences(body,lines,height,autofix=True):
    """Compare independently recognized lines to a unique local Markdown
    interval. Only a two-sided contextual match can propose changes.
    Page order from Tesseract is deliberately ignored. All replacements are
    local: one-token pure spacing or visually anomalous single-word repair.
    Plausible alternative words, insertions and deletions remain review-only.
    """
    tokens=md_tokens(body); keys=seq(tokens); n=len(tokens)
    index=defaultdict(list)
    for i in range(n-2):index[tuple(keys[i:i+3])].append(i)
    protected=protected_ranges(body)
    proposals={}; reviews=set(); candidates=set(); unanchored=0; anchored=0; total=0
    for _,words in lines:
        ot,conf,origins=line_tokens(words); ok=seq(ot); m=len(ok)
        if m<5:continue
        total+=1
        # Anchor independently on a unique 3-word shingle, not a document-wide
        # edit distance: OCR columns can arrive in a different order.
        offsets=[]
        for j in range(m-2):
            positions=index.get(tuple(ok[j:j+3]),[])
            if len(positions)==1:offsets.append(positions[0]-j)
        if not offsets:
            mid=sum(w.y+w.height/2 for w in words)/len(words)/max(height,1)
            if m>=7 and .08<mid<.92 and sum(c>=85 for c in conf)>=m*.85:unanchored+=1
            continue
        offsets.sort(); center=offsets[len(offsets)//2]
        # Reject ambiguous alignments that imply another part of the page.
        if any(abs(o-center)>6 for o in offsets):continue
        start=max(0,center-7);end=min(n,center+m+7)
        sm=SequenceMatcher(None,keys[start:end],ok,autojunk=False)
        ops=sm.get_opcodes()
        if sum(b-a for tag,a,b,_,_ in ops if tag=="equal")<max(4,m*.60):continue
        anchored+=1
        for j,(tag,a,b,c,d) in enumerate(ops):
            if tag=="equal" or j==0 or j==len(ops)-1:continue
            l=ops[j-1];r=ops[j+1]
            if l[0]!="equal" or r[0]!="equal" or l[2]-l[1]<2 or r[2]-r[1]<2:continue
            # Evidence must be high confidence for the changed tokens and
            # both close anchors. Do not repair low-confidence OCR guesses.
            nearby=conf[max(0,c-2):min(m,d+2)]
            if not nearby or min(nearby)<85:continue
            before=tokens[start+a:start+b]; after=ot[c:d]
            old=" ".join(t.text for t in before);new=" ".join(t.text for t in after)
            if len(before)>4 or len(after)>4:continue
            if not old and not new:continue
            # Ignore case/punctuation-only differences already invisible to
            # normalized token matching; flag all other plausible mismatches.
            action=False
            if autofix and len(before)==1 and after:
                t=before[0]
                raw=body[t.start:t.end]
                if raw!=t.text or overlaps(t.start,t.end,protected):continue
                if (len(after)==2 and all(x.text.isalpha() and len(x.text)>=2 for x in after)
                        and raw=="".join(x.text for x in after)
                        and origins[c] is not origins[c+1]
                        and origins[c].text==after[0].text and origins[c+1].text==after[1].text
                        and origins[c+1].x-origins[c].x-origins[c].width>=.12*min(origins[c].height,origins[c+1].height)):
                    action=True;kind="word spacing"
                elif len(after)==1 and anomalies(raw):
                    reg=Region(0,"word",(0,0,0,0),raw,"independent line evidence")
                    _,change=word_replacement(body,reg,after[0].text)
                    if change:action=True;kind="anomalous word"
                if action:
                    key=(t.start,t.end)
                    value=(new,old,kind)
                    if key in proposals and proposals[key]!=value:proposals[key]=None
                    else:proposals[key]=value
            if not action:
                reviews.add((old,new))
                # A second *different* engine may resolve single-word glyph
                # disagreements, but never plausible new words automatically
                # on the strength of a single OCR read. Deliberately exclude
                # case changes, short words, numbers, accents-only changes,
                # insertions/deletions and ambiguous locations.
                if (autofix and len(before)==len(after)==1 and old.isalpha() and new.isalpha()
                        and len(old)>=5 and len(new)>=5 and conf[c]>=90
                        and old[0].isupper()==new[0].isupper()
                        and old.isupper()==new.isupper()
                        and 0.80<=SequenceMatcher(None,old.casefold(),new.casefold(),autojunk=False).ratio()
                        and not overlaps(before[0].start,before[0].end,protected)
                        and body[before[0].start:before[0].end]==old
                        and sum(t.text==old for t in tokens)==1
                        and unicodedata.normalize("NFKD",old).encode("ascii","ignore").lower()!=unicodedata.normalize("NFKD",new).encode("ascii","ignore").lower()):
                    candidates.add((old,new))
    applied=[]
    for (a,b),value in sorted(proposals.items(),reverse=True):
        if value is None:continue
        new,old,kind=value
        body=body[:a]+new+body[b:]
        applied.append({"before":old,"after":new,"kind":kind})
    return body,list(reversed(applied)),sorted(reviews),sorted(candidates),anchored,unanchored,total

def hybrid_assist(source,text,options,run_light,run_marker,emit,stop=None):
    """Tesseract-first orchestration; old Marker-only fallback is still available.
    run_light(image_path, output_base, psm, dpi) -> TSV string.
    No file outside the caller's temporary directory is written.
    """
    if not options.get("marker_fallback",True):run_marker=None
    if run_light is None:
        emit("OCR routing: Tesseract unavailable; using Marker only for planned regions.")
        out,report,issues=assist_document(source,text,options,run_marker,emit,stop)
        report["tesseract_available"]=False
        report["marker_repairs"]=report.get("accepted_regions",0)
        report["tesseract_repairs"]=0
        return out,report,["Tesseract unavailable; independent scan audit was not performed."]+issues
    matches=list(MARKERS.finditer(text))
    report={"tesseract_available":True,"attempted_regions":0,"accepted_regions":0,
            "audit_pages":0,"review_differences":0,"unanchored_lines":0,
            "tesseract_repairs":0,"marker_repairs":0,"changes":[]}
    issues=[]
    with pymupdf.open(source) as doc,tempfile.TemporaryDirectory(prefix="light-ocr-") as td:
        if [int(m[1]) for m in matches]!=list(range(len(doc))):
            return text,report,["OCR skipped: physical markers do not match source pages."]
        root=Path(td);bodies=[text[m.end():matches[i+1].start() if i+1<len(matches) else len(text)] for i,m in enumerate(matches)]
        regions,notices=plan_regions(doc,options)
        if not options.get("lexical_ocr",True):regions=[r for r in regions if r.kind=="scan"]
        for notice in notices:emit(notice)
        emit(f"OCR routing: {len(regions)} targeted region(s); Tesseract first.")
        rejected=[];scans=defaultdict(list);light_failed=False;generic_error=None
        report["planned_regions"]=len(regions)
        report["tesseract_attempted_regions"]=0
        page_reviews={};cross_candidates={};line_candidates=[]
        for region in regions:
            if stop is not None and stop.is_set():return text,report,["OCR cancelled."]
            if light_failed:rejected.append(region);continue
            report["attempted_regions"]+=1
            report["tesseract_attempted_regions"]+=1
            emit(f"Page {region.page+1}: Tesseract {region.kind} - {region.reason}.")
            try:
                recognized,low,mean=region_evidence(doc[region.page],region,run_light,root)
            except Exception as exc:
                light_failed=True;generic_error=str(exc);rejected.append(region)
                continue
            if region.kind=="scan":
                scans[region.page].append((region,recognized,mean))
                continue
            emit(f"Page {region.page+1}: Tesseract {region.kind} returned {recognized[:170]!r} (min confidence {low:.1f}).")
            new=bodies[region.page];change=None
            if low>=75:
                if region.kind=="heading":
                    # Preserve the all-capital appearance when the original
                    # hidden layer and new OCR are both overwhelmingly uppercase.
                    if upper_ratio(region.source)>=.80 and upper_ratio(recognized)>=.70:
                        recognized=recognized.upper()
                    new,change=heading_replacement(new,region,recognized)
                else:new,change=word_replacement(new,region,recognized)
            if change:
                bodies[region.page]=new
                report["accepted_regions"]+=1;report["tesseract_repairs"]+=1
                report["changes"].append({"page":region.page+1,"kind":region.kind,"method":"Tesseract crop","bbox":[round(x,2) for x in region.box]})
                emit(f"Page {region.page+1}: accepted by Tesseract: {change['before']} -> {change['after']}")
            else:
                rejected.append(region)
                emit(f"Page {region.page+1}: targeted result not safe; eligible for Marker fallback.")
        for page,results in scans.items():
            expected=[r for r in regions if r.page==page and r.kind=="scan"]
            results.sort(key=lambda t:t[0].group)
            recovered="\n\n".join(t[1].strip() for t in results)
            if len(results)==len(expected) and all(mean>=70 and valid_scan(s,"") for _,s,mean in results) and valid_scan(recovered,expected[0].source):
                # For near-empty source only; never discard meaningful MD content.
                existing=bodies[page].strip()
                from ocr_assist import PLACEHOLDER, LEGACY_PLACEHOLDER
                if existing in ("",PLACEHOLDER,LEGACY_PLACEHOLDER) or len(md_tokens(existing))<=len(md_tokens(expected[0].source))+2:
                    bodies[page]="\n\n"+recovered+"\n\n"
                    report["accepted_regions"]+=len(results);report["tesseract_repairs"]+=len(results)
                    report["changes"].append({"page":page+1,"kind":"scan","method":"Tesseract","regions":len(results)})
                    issues.append(f"Page {page+1}: text recovered by OCR from short/missing layer; verify reading order, styles, headers and folio.")
                    emit(f"Page {page+1}: recovered from {len(results)} Tesseract image region(s).")
                    continue
            for r in expected:
                if r not in rejected:rejected.append(r)
        if generic_error:
            issues.append(f"Tesseract failed: {generic_error}. Remaining target regions will use Marker if available; scan audit skipped.")
            emit(issues[-1])
        # Full-page evidence only for scanned pages with an existing layer.
        # The default Balanced policy audits high-risk scans first, then may
        # sample a bounded number of nearby scans if multiple audited pages
        # show credible lexical OCR errors. No whole-document escalation.
        scan_pages={r.page for r in regions if r.kind=="scan"}
        audit_scope=options.get("audit_scope","all") if options.get("ocr_audit",True) and options.get("lexical_ocr",True) else "none"
        audit_enabled=audit_scope!="none"
        balanced=options.get("performance_profile")=="Balanced"
        consensus=bool(run_marker is not None and options.get("ocr_consensus",True))
        report.update(audit_scope=audit_scope,audit_skipped_scans=0,probe_pages=0,probe_physical_pages=[])
        target_pages={r.page for r in regions if r.kind!="scan"}
        from performance import audit_risk
        if audit_enabled and not light_failed:
            jobs=[];skipped=[];strong_pages=set();strong_count=0
            for i,page in enumerate(doc):
                if stop is not None and stop.is_set():return text,report,["OCR cancelled."]
                profile,coverage,hidden=page_profile(page)
                if i in scan_pages:continue
                emit(f"Page {i+1}: diagnosis {profile} (largest image {coverage:.0%}, invisible text {hidden:.0%}).")
                if profile!="scan/text layer":continue
                if audit_scope=="risky":
                    sources=options.get("_source_texts")
                    source_text=sources[i] if sources is not None else page.get_text()
                    reason=audit_risk(i,source_text,options.get("structural_pages",[]),target_pages,options.get("_risk_pages",set()))
                    if not reason:
                        skipped.append(i)
                        continue
                    emit(f"Page {i+1}: selective scan audit - {reason}.")
                jobs.append((i,False))
            initial=len(jobs); completed=set()
            for job_index,(i,probe) in enumerate(jobs):
                if stop is not None and stop.is_set():return text,report,["OCR cancelled."]
                page=doc[i]
                try:
                    image=root/"page.pgm"
                    dpi,height=render_pgm(page,page.rect,image,dpi=220 if probe else 300)
                    lines=parse_tsv(run_light(image,root/"page-ocr",3,dpi))
                except Exception as exc:
                    issues.append(f"Page {i+1}: independent OCR audit failed: {exc}; remaining audit skipped.")
                    break
                completed.add(i)
                if probe:
                    report["probe_pages"]+=1;report["probe_physical_pages"].append(i+1)
                else:report["audit_pages"]+=1
                if not lines:
                    issues.append(f"Page {i+1}: independent OCR returned no text; review.")
                else:
                    # Probe text is a locator only. It never drives a
                    # one-engine correction or full-page legacy replacement.
                    new,changes,reviews,candidates,anchored,unanchored,total=full_page_differences(bodies[i],lines,height,options.get("autofix",True) and not probe)
                    bodies[i]=new
                    page_reviews[i]=set(reviews)
                    if candidates:cross_candidates[i]=candidates
                    if options.get("autofix",True) and (audit_scope=="all" or consensus):
                        from line_refine import discover
                        try:
                            structural=i+1 in options.get("structural_pages",[])
                            found=discover(page,bodies[i],lines,dpi,structural,
                                           limit=8 if structural else 4,stop=stop,probe=probe)
                            line_candidates.extend(found)
                            if not probe:
                                count=sum(1 for c in found if any(not d.spacing and d.confidence>=85 for d in c.first_diffs))
                                # Also allow uniquely anchored legacy candidates.
                                count=max(count,len(candidates))
                                if count:
                                    strong_pages.add(i);strong_count+=count
                        except Exception as exc:
                            issues.append(f"Page {i+1}: contextual line planning failed ({exc}); ordinary audit retained.")
                    report["unanchored_lines"]+=unanchored
                    report["tesseract_repairs"]+=len(changes)
                    for c in changes:
                        report["changes"].append({"page":i+1,"kind":c["kind"],"method":"Tesseract independent audit","before":c["before"],"after":c["after"]})
                        emit(f"Page {i+1}: OCR audit accepted {c['before']!r} -> {c['after']!r}.")
                    emit(f"Page {i+1}: {'OCR probe' if probe else 'OCR audit'} - {anchored}/{total} eligible lines anchored, {len(changes)} repairs, {len(reviews)} lexical differences, {unanchored} unanchored high-confidence lines.")
                    if unanchored:issues.append(f"Page {i+1}: {unanchored} high-confidence OCR line(s) did not align; possible omitted text or OCR error. Review source.")
                if job_index==initial-1 and balanced and consensus and len(strong_pages)>=2 and strong_count>=3 and skipped:
                    # At most four additional 220-DPI probes, only near
                    # independently suspect pages and never recursively.
                    order=sorted(skipped,key=lambda p:(min(abs(p-q) for q in strong_pages),p))
                    probes=[p for p in order if min(abs(p-q) for q in strong_pages)<=4][:min(4,max(2,len(strong_pages)))]
                    if probes:
                        jobs.extend((p,True) for p in probes)
                        emit(f"OCR routing: recurring lexical OCR anomalies on {len(strong_pages)} audited pages; bounded follow-up probes on {', '.join(str(p+1) for p in probes)}.")
            report["audit_skipped_scans"]=len([p for p in skipped if p not in completed])
            for p in skipped:
                if p not in completed:emit(f"Page {p+1}: scan audit skipped (no strong risk signal; not independently verified).")
        # Contextual and legacy confirmation use one invocation, while
        # subsequent fallback or folio checks remain independent phases.
        if (line_candidates or (consensus and cross_candidates)) and options.get("autofix",True) and not (stop is not None and stop.is_set()):
            from line_refine import refine
            try:
                line_report,line_changes,line_reviews,handled=refine(
                    doc,bodies,line_candidates,run_light,
                    run_marker if consensus else None,root,emit,stop,
                    strategy="balanced" if balanced else "precision",
                    legacy_candidates=cross_candidates if consensus else None)
                report["line_refinement"]=line_report
                report["tesseract_repairs"]+=line_report["accepted_spacing"]
                report["marker_repairs"]+=line_report["accepted_consensus"]+line_report["accepted_legacy"]
                if line_report["legacy_pages"]:report["consensus_pages"]=line_report["legacy_pages"]
                report["changes"].extend(line_changes)
                for i,rs in line_reviews.items():page_reviews.setdefault(i,set()).update(rs)
                for change in line_changes:
                    i=change["page"]-1
                    page_reviews.setdefault(i,set()).discard((change["before"],change["after"]))
            except Exception as exc:
                issues.append(f"Contextual OCR could not finish ({exc}); safe ordinary audit retained.")
        for i,reviews in page_reviews.items():
            report["review_differences"]+=len(reviews)
            if reviews:
                sample="; ".join(f"{a or '∅'} / {b or '∅'}" for a,b in sorted(reviews)[:12])
                issues.append(f"Page {i+1}: independent OCR differences retained (MD / OCR): {sample}"+(f" (+{len(reviews)-12} more)" if len(reviews)>12 else "")+".")
        # The old Marker workflow handles unresolved planned targets.
        # If a page has multiple scan regions, send all rather than mixing
        # partial results from different backends.
        # Even in fallback, do not allow a short PDF text layer to replace
        # a meaningful main Markdown page.
        from ocr_assist import PLACEHOLDER,LEGACY_PLACEHOLDER
        eligible=[]
        for r in rejected:
            existing=bodies[r.page].strip()
            if r.kind=="scan" and existing not in ("",PLACEHOLDER,LEGACY_PLACEHOLDER) and len(md_tokens(existing))>len(md_tokens(r.source))+2:
                issues.append(f"Page {r.page+1}: nonempty Markdown retained; scan reconstruction skipped.")
            else:eligible.append(r)
        rejected=eligible
        result=assemble(text,matches,bodies)
        if rejected and run_marker is not None:
            if stop is not None and stop.is_set():return text,report,["OCR cancelled."]
            emit(f"OCR routing: Marker fallback for {len(rejected)} unresolved target region(s).")
            result,fallback,warnings=assist_document(source,result,options,run_marker,emit,stop,regions_override=rejected)
            report["marker_repairs"]+=fallback.get("accepted_regions",0)
            report["accepted_regions"]+=fallback.get("accepted_regions",0)
            # Count unique attempted original targets, not repeated attempts.
            report["attempted_regions"]=max(report["attempted_regions"],report["accepted_regions"])

            report["marker_attempted_regions"]=fallback.get("attempted_regions",0)
            report["changes"] += [dict(c,method="Marker "+c.get("method","scan")) for c in fallback.get("changes",[])]
            issues.extend(warnings)
        elif rejected:
            for r in rejected:issues.append(f"Page {r.page+1}: {r.kind} OCR unresolved; original retained ({r.source[:120]}). Marker fallback not available/enabled.")
        emit(f"OCR final: {report['tesseract_repairs']} Tesseract repair(s), {report['marker_repairs']} Marker repair(s), {report['audit_pages']} independently audited page(s), {report['probe_pages']} follow-up probe(s), {report['audit_skipped_scans']} scan(s) skipped by risk routing.")
        return result,report,issues
