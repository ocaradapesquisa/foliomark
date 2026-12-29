"""Local selective OCR: raster crops from the source PDF, isolated from surrounding
columns. Only anchored, conservative replacements enter the main Markdown.
No LLM, translation, spelling dictionary, or external service."""
from dataclasses import dataclass
from pathlib import Path
from difflib import SequenceMatcher
import re
import unicodedata
import pymupdf
from pdf_tools import MARKERS
from layout_tools import analyze_layout,edge_plan,safe_gutter
from quality_tools import md_tokens,seq,protected_ranges,overlaps

@dataclass
class Region:
    page: int
    kind: str
    box: tuple
    source: str
    reason: str
    group: int=0

PLACEHOLDER="> Page has no extracted text. Check the PDF."
LEGACY_PLACEHOLDER="> Página sem conteúdo textual extraído. Confira o PDF."

def ascii_key(text):
    return "".join(c.lower() for c in unicodedata.normalize("NFKD",text)
                   if c.isascii() and c.isalnum())

def confusable_key(text):
    s=ascii_key(text)
    return s.translate(str.maketrans("017258","oitzsb"))

def anomalies(text):
    """Strong visual anomaly only; do not assume foreign names are typos."""
    return len(re.findall(r"[\ufffd\u25a0\u25a1]|\b(?:[A-Za-z]{1,}[0-9][A-Za-z0-9]{2,}|[A-Za-z]{2,}[0-9]+[A-Za-z]{1,}|[0-9][A-Za-z]{2,}[0-9])\b",text))

def upper_ratio(s):
    letters=[c for c in s if c.isalpha()]
    return sum(c.isupper() for c in letters)/max(1,len(letters))

def rect_for_words(words):
    return pymupdf.Rect(min(w[0] for w in words),min(w[1] for w in words),
                       max(w[2] for w in words),max(w[3] for w in words))

def add_margin(rect,page,pad=3,ypad=None):
    ypad=pad if ypad is None else ypad
    return pymupdf.Rect(rect.x0-pad,rect.y0-ypad,rect.x1+pad,rect.y1+ypad)&page.rect

def visible_gutter(page):
    """Conservative image-only two-column signal. Require a nearly empty
    vertical strip through the whole printed area; otherwise do not split.
    The ink test also distinguishes a genuinely blank physical page."""
    pix=page.get_pixmap(matrix=pymupdf.Matrix(.65,.65),colorspace=pymupdf.csGRAY,alpha=False)
    w,h=pix.width,pix.height;s=pix.samples
    if not w or not h:return False,None
    dark=sum(c<160 for c in s)
    if dark/(w*h)<.0014:
        # A few lines or a single printed folio may occupy less than 0.14%
        # of an otherwise white page. Low-resolution antialiasing can also
        # move thin strokes above the fixed threshold. Check again at higher
        # resolution before declaring the physical page blank.
        detail=page.get_pixmap(matrix=pymupdf.Matrix(1.5,1.5),
                               colorspace=pymupdf.csGRAY,alpha=False)
        dw,dh=detail.width,detail.height
        samples=detail.samples
        if not dw or not dh or not samples:return False,None
        # Estimate the background from a bounded sample. Allow faded ink
        # on a pale scan while rejecting uniform white/gray paper.
        sample=sorted(samples[::max(1,len(samples)//12000)])
        background=sample[min(len(sample)-1,int(len(sample)*.85))]
        threshold=min(210,background-28)
        if threshold<0:return False,None
        mask=samples.translate(bytes(int(x<=threshold) for x in range(256)))
        if mask.count(1)<24:return False,None
        # Require nearby rows of contrast, not just isolated dark specks.
        # Sparse ink is not enough evidence to establish a column gutter.
        previous=False
        for y in range(dh):
            row=mask[y*dw:(y+1)*dw]
            strong=row.count(1)>=4
            if strong and previous:return True,None
            previous=strong
        return False,None
    left,right=int(w*.08),int(w*.92); top,bot=int(h*.025),int(h*.975)
    counts=[0]*w
    for y in range(top,bot):
        row=s[y*w:(y+1)*w]
        for x in range(left,right):
            counts[x]+=row[x]<170
    height=max(1,bot-top); width=max(2,round(w*.009))
    candidates=[]
    for x in range(int(w*.40),int(w*.60)):
        if max(counts[x-width:x+width+1],default=height)>height*.006:continue
        left_ink=sum(counts[left:x-width]);right_ink=sum(counts[x+width:right])
        if min(left_ink,right_ink)<max(left_ink,right_ink)*.33 or min(left_ink,right_ink)<height*.6:continue
        candidates.append((sum(counts[x-width:x+width+1]),abs(x-w/2),x))
    if not candidates:return True,None
    x=min(candidates)[2]
    return True,page.rect.x0+page.rect.width*x/w

def plan_regions(doc,options,limit=32):
    """Select centered visibly suspicious headings, long corrupted words, and
    pages with insufficient text. Cap small OCR regions; do not cap scan pages."""
    cached=options.get("_analysis_cache")
    geo,heads,feet,folios=cached[0] if cached else analyze_layout(doc)
    small=0; result=[]; notices=[]
    for i,page in enumerate(doc):
        p=geo[i];top,bottom=edge_plan(p,heads[i],feet[i],folios[i])
        excluded=(set() if options.get("headers") else top)|(set() if options.get("footers") else bottom)
        short=len(" ".join(p.textos).strip())<30
        if short:
            ink,cut=visible_gutter(page)
            if not ink:
                notices.append(f"Page {i+1}: appears blank; no OCR requested.")
                continue
            if cut is None:
                result.append(Region(i,"scan",tuple(page.rect)," ".join(p.textos),"Text layer missing/short; no safe image gutter"))
            else:
                r=page.rect
                result.extend([Region(i,"scan",tuple(pymupdf.Rect(r.x0,r.y0,cut,r.y1))," ".join(p.textos),"Text layer missing/short; isolated left column",0),
                               Region(i,"scan",tuple(pymupdf.Rect(cut,r.y0,r.x1,r.y1))," ".join(p.textos),"Text layer missing/short; isolated right column",1)])
            continue
        if not options.get("lexical_ocr",True):
            if anomalies(" ".join(p.textos)):
                notices.append(f"Page {i+1}: anomalous source glyphs retained for review (Academic; lexical OCR disabled).")
            continue
        per_page=0
        # The structural converter has already selected a spatially
        # deduplicated source line. Use that exact line as the OCR anchor.
        from structure_tools import analyze as analyze_structure
        structure=cached[1][i] if cached else analyze_structure(page,p,safe_gutter(p,top|bottom))
        structural_heading=False
        if structure and structure.removed:
            ordered=sorted(structure.lines,key=lambda l:l.mid)
            for k,line in enumerate(ordered[:4]):
                q=pymupdf.Rect(line.box)
                if q.y1>page.rect.height*.12 or abs((q.x0+q.x1)/2-page.rect.width/2)>page.rect.width*.13:continue
                if not anomalies(line.text) or upper_ratio(line.text)<.60 or len(line.text)<9:continue
                next_y=min((l.box[1] for l in ordered if l.box[1]>q.y1),default=page.rect.height)
                if next_y-q.y1<1:continue
                pad=min(4,(next_y-q.y1)/2,q.y0)
                clip=pymupdf.Rect(0,q.y0-pad,page.rect.width,q.y1+pad)&page.rect
                if small<limit:
                    result.append(Region(i,"heading",tuple(clip),line.text,"Duplicate-layer heading; unique geometry anchor"))
                    small+=1;per_page+=1;structural_heading=True
                break
        # A title before the columns often appears in several PDF text blocks.
        # Examine only the top 12%, requiring an anomalous all-capital/centered line.
        used=set()
        for j,ws in enumerate(p.linhas[:4] if not structural_heading else []):
            if j in excluded or not ws or small>=limit or per_page>=3:continue
            q=rect_for_words(ws); line=p.textos[j]
            if q.y1>page.rect.height*.12:continue
            centered=abs((q.x0+q.x1)/2-page.rect.width/2)<page.rect.width*.13
            if not centered or len(line)<9 or len(line)>120 or not anomalies(line):continue
            if upper_ratio(line)<.60:continue
            # Crop the full spanning title, NOT the two columns individually.
            # Avoid the next baseline; ensure a true gap around the heading.
            prev_bottom=rect_for_words(p.linhas[j-1]).y1 if j>0 else 0
            next_top=rect_for_words(p.linhas[j+1]).y0 if j+1<len(p.linhas) else page.rect.height
            if q.y0-prev_bottom<1 or next_top-q.y1<1:continue
            # OCR layers in scans can be horizontally compressed or offset.
            # Use the *entire* horizontal band between the adjacent baselines;
            # otherwise even a correctly detected heading can be cut off.
            ypad=min(4,(q.y0-prev_bottom)/2,(next_top-q.y1)/2)
            clip=pymupdf.Rect(page.rect.x0,q.y0-ypad,page.rect.x1,q.y1+ypad)&page.rect
            result.append(Region(i,"heading",tuple(clip),line,"Suspicious centered uppercase heading"))
            used.add(j);small+=1;per_page+=1
        # Single word crop: high-signal mixed digit/letters or replacement glyph.
        # Avoid abbreviations, numbers, formulas, and tokens shorter than 6 letters.
        for j,ws in enumerate(p.linhas):
            if j in excluded or j in used or per_page>=3 or small>=limit:continue
            for k,w in enumerate(ws):
                token=w[4].strip(".,;:!?'\"()[]{}“”‘’")
                if len(token)<7 or len(token)>32 or not anomalies(token):continue
                if not re.fullmatch(r"[A-Za-z\d\ufffd\u25a0\u25a1]+",token):continue
                if len(re.findall(r"[A-Za-z]",token))<5 or sum(c.isdigit() for c in token)>2:continue
                if not any(c.isupper() for c in token) or not (upper_ratio(token)>.68 or "\ufffd" in token):continue
                q=pymupdf.Rect(w[:4])
                prev=ws[k-1][2] if k else 0; nxt=ws[k+1][0] if k+1<len(ws) else page.rect.width
                # Never allow crop to contain neighboring text or another column.
                pad=min(2.5,max(.35,(q.x0-prev)/2),max(.35,(nxt-q.x1)/2))
                clip=add_margin(q,page,pad,1.2)
                result.append(Region(i,"word",tuple(clip),token,"Suspicious long mixed-letter token"))
                small+=1;per_page+=1
                if small>=limit or per_page>=3:break
    if small>=limit:notices.append(f"Selective OCR: reached the {limit}-region limit for suspicious text; remaining regions not scanned.")
    return result,notices

def write_crop_pdf(doc,regions,dest):
    """Image-only pages ensure the old hidden text cannot be reused by OCR.
    Keep each crop isolated, including independently cropped columns."""
    with pymupdf.open() as out:
        for r in regions:
            clip=pymupdf.Rect(r.box)&doc[r.page].rect
            if clip.is_empty or clip.width<2 or clip.height<2:raise ValueError("Empty OCR crop")
            # Scale tiny headings/words so small text remains suitable for OCR.
            zoom=4 if r.kind!="scan" else 2.6
            pix=doc[r.page].get_pixmap(matrix=pymupdf.Matrix(zoom,zoom),clip=clip,
                                      colorspace=pymupdf.csRGB,alpha=False)
            width=max(120,clip.width+16);height=max(58,clip.height+16)
            p=out.new_page(width=width,height=height)
            # Preserve original proportions; generous white margin avoids clipping.
            marginx=(width-clip.width)/2;marginy=(height-clip.height)/2
            p.insert_image(pymupdf.Rect(marginx,marginy,marginx+clip.width,marginy+clip.height),pixmap=pix)
        out.save(dest,garbage=4,deflate=True)

def split_ocr_output(text,n):
    matches=list(MARKERS.finditer(text))
    if not matches and n==1:return [text.strip()]
    ids=[int(m[1]) for m in matches]
    if ids!=list(range(n)):raise ValueError(f"OCR page markers did not match the crop batch ({len(ids)}/{n}).")
    return [text[m.end():matches[i+1].start() if i+1<n else len(text)].strip() for i,m in enumerate(matches)]

def plain_short(text):
    s=text.strip()
    if not s or "\n\n" in s or re.search(r"\!\[|\[[^\]]+\]\(|\||```|<[^>]+>",s):return None
    s=re.sub(r"(?m)^\s*#{1,6}\s+","",s)
    s=re.sub(r"[*_`]+","",s)
    return re.sub(r"\s+"," ",s).strip()

def heading_replacement(body,region,recognized):
    """Exact original-token coverage over standalone short MD blocks, even if
    the old spanning heading was split at the column boundary."""
    new=plain_short(recognized)
    if not new or not 2<=len(new.split())<=16 or anomalies(new):return body,None
    old=region.source; a,b=confusable_key(old),confusable_key(new)
    if not a or not .62<=len(b)/len(a)<=1.43:return body,None
    if SequenceMatcher(None,a,b,autojunk=False).ratio()<.48:return body,None
    if upper_ratio(old)>.6 and upper_ratio(new)<.48:return body,None
    original=seq(md_tokens(old))
    if len(original)<3:return body,None
    blocks=[]
    for m in re.finditer(r"(?m)^[^\n]+$",body):
        line=m[0].strip()
        # Standalone title fragments, never table/list/prose content.
        if not line or len(line)>140 or re.match(r"\s*(?:\d+[.)]\s|\||[-+]\s|>)",line):continue
        if overlaps(m.start(),m.end(),protected_ranges(body)):continue
        q=seq(md_tokens(line))
        if q and len(q)<=len(original) and any(original[j:j+len(q)]==q for j in range(len(original)-len(q)+1)):
            blocks.append((m.start(),m.end(),q))
    # Assemble exact title tokens in original order. Every block must be unique.
    pos=0;selected=[]
    for start,end,tokens in blocks:
        if tokens==original[pos:pos+len(tokens)]:
            selected.append((start,end,tokens));pos+=len(tokens)
            if pos==len(original):break
    if pos!=len(original) or not selected:return body,None
    if selected[0][0]>max(600,len(body)*.09):return body,None
    if any(sum(1 for _,_,x in blocks if x==q)!=1 for _,_,q in selected):return body,None
    # Replace first fragment; remove only later verified title lines.
    output=body
    for j,(a0,b0,_) in reversed(list(enumerate(selected))):
        output=output[:a0]+("## "+new if j==0 else "")+output[b0:]
    return output,{"before":old,"after":new}

def word_replacement(body,region,recognized):
    new=plain_short(recognized)
    # OCR may see an opening parenthesis or closing comma outside the
    # damaged word. Preserve the punctuation from the main Markdown.
    if new:new=new.strip(".,;:!?'\"()[]{}“”‘’")
    if not new or not new.isalpha() or len(new)<5 or anomalies(new):return body,None
    old=region.source;a,b=confusable_key(old),confusable_key(new)
    if not a or not .80<=len(b)/len(a)<=1.20:return body,None
    if SequenceMatcher(None,a,b,autojunk=False).ratio()<.80:return body,None
    matches=list(re.finditer(r"(?<![^\W_])"+re.escape(old)+r"(?![^\W_])",body))
    if len(matches)!=1:return body,None
    m=matches[0]
    if overlaps(m.start(),m.end(),protected_ranges(body)):return body,None
    if new==old or (upper_ratio(old)>.68 and upper_ratio(new)<.68):return body,None
    return body[:m.start()]+new+body[m.end():],{"before":old,"after":new}

def fallback_heading(body,region,page_md):
    """Read only a unique, highly similar standalone heading near the top."""
    found={}
    for m in re.finditer(r"(?m)^[^\n]+$",page_md):
        if m.start()>max(600,len(page_md)*.09):break
        line=m[0].strip()
        if not line or len(line)>140 or re.match(r"\s*(?:\d+[.)]\s|\||[-+]\s|>)",line):continue
        candidate=plain_short(line)
        if not candidate or upper_ratio(candidate)<.60:continue
        if SequenceMatcher(None,confusable_key(region.source),confusable_key(candidate),autojunk=False).ratio()<.70:continue
        revised,change=heading_replacement(body,region,line)
        if change:found.setdefault(change["after"],[]).append((revised,change))
    if len(found)==1:
        group=next(iter(found.values()))
        if len(group)==1:return group[0]
    return body,None

def fallback_word(body,region,page_md):
    """Require a unique source occurrence and strong contiguous context in
    the OCR page, not merely a similar-looking word somewhere on the page."""
    source=md_tokens(body);other=md_tokens(page_md)
    positions=[i for i,t in enumerate(source) if t.text==region.source]
    if len(positions)!=1:return body,None
    i=positions[0];left=seq(source[max(0,i-5):i]);right=seq(source[i+1:i+6])
    matches=[]
    for j,t in enumerate(other):
        if not t.text.isalpha() or anomalies(t.text):continue
        if SequenceMatcher(None,confusable_key(region.source),confusable_key(t.text),autojunk=False).ratio()<.80:continue
        a=seq(other[max(0,j-5):j]);b=seq(other[j+1:j+6])
        l=0;r=0
        for x,y in zip(reversed(left),reversed(a)):
            if x!=y:break
            l+=1
        for x,y in zip(right,b):
            if x!=y:break
            r+=1
        if not ((l>=2 and r>=2) or l>=4 or r>=4):continue
        revised,change=word_replacement(body,region,t.text)
        if change:matches.append((revised,change))
    return matches[0] if len(matches)==1 else (body,None)

def valid_scan(text,old):
    # Preserve Markdown output from a whole-page/column image only if it has
    # real textual content and no image/path references to temporary crops.
    if not text.strip() or re.search(r"!\[|<img\b|\{\d+\}-{48}",text,re.I):return False
    new=seq(md_tokens(text));existing=seq(md_tokens(old))
    if len(new)<2:return False
    if existing and len(existing)>=2:
        from collections import Counter
        common=sum((Counter(new)&Counter(existing)).values())
        if common/len(existing)<.60 or len(new)<len(existing):return False
    return True

def assist_document(source,text,options,run_batch,emit,stop=None,regions_override=None):
    """run_batch(crop_path, output_dir) invokes the real local Marker executable.
    Returns modified native page-marker text, report, and review messages."""
    matches=list(MARKERS.finditer(text))
    issues=[];report={"attempted_regions":0,"accepted_regions":0,"changes":[]}
    import tempfile
    with pymupdf.open(source) as doc:
        if [int(m[1]) for m in matches]!=list(range(len(doc))):
            return text,report,["Selective OCR skipped: native page markers did not match physical pages."]
        bodies=[text[m.end():matches[i+1].start() if i+1<len(matches) else len(text)] for i,m in enumerate(matches)]
        regions,notices=plan_regions(doc,options) if regions_override is None else (list(regions_override),[])
        for notice in notices:emit(notice)
        if not regions:return text,report,issues
        emit(f"Selective OCR: {len(regions)} candidate region(s).")
        if run_batch is None:return text,report,["Selective OCR candidates found, but Marker is unavailable. Main conversion retained."]
        # Group contiguous regions in bounded batches; each crop remains an
        # independent image-only PDF page. Run a single Marker process per batch.
        scan_results={}
        rejected=[]
        for start in range(0,len(regions),12):
            if stop is not None and stop.is_set():return text,report,["Selective OCR cancelled."]
            batch=regions[start:start+12]
            with tempfile.TemporaryDirectory(prefix="marker-ocr-") as td:
                root=Path(td);crop=root/"regions.pdf";out=root/"out";out.mkdir()
                try:
                    write_crop_pdf(doc,batch,crop)
                    report["attempted_regions"]+=len(batch)
                    md=run_batch(crop,out)
                    results=split_ocr_output(md,len(batch))
                except Exception as exc:
                    issues.append(f"Selective OCR crop batch failed: {exc}. Retrying eligible headings/words with full-page evidence.")
                    rejected.extend(r for r in batch if r.kind!="scan")
                    for r in batch:
                        if r.kind=="scan":issues.append(f"Page {r.page+1}: scan OCR batch failed; source retained.")
                    continue
                for region,recognized in zip(batch,results):
                    page=region.page
                    if region.kind=="scan":
                        scan_results.setdefault(page,[]).append((region,recognized))
                        continue
                    preview=re.sub(r"\s+"," ",recognized).strip()[:180]
                    emit(f"Page {page+1}: OCR {region.kind} crop returned: {preview!r}")
                    if region.kind=="heading":new,change=heading_replacement(bodies[page],region,recognized)
                    else:new,change=word_replacement(bodies[page],region,recognized)
                    if change:
                        bodies[page]=new
                        report["changes"].append({"page":page+1,"kind":region.kind,"bbox":[round(x,2) for x in region.box],"method":"crop"})
                        report["accepted_regions"]+=1
                        emit(f"Page {page+1}: OCR {region.kind} accepted: {change['before']} -> {change['after']}")
                    else:
                        rejected.append(region)
        # If the isolated crop could not be safely used, use the normal page
        # context as secondary evidence. Never merge the page's OCR body.
        # Full pages often better suit Marker's layout model than tiny crops.
        fallback_pages=sorted({r.page for r in rejected})
        if fallback_pages:
            emit(f"Selective OCR: retrying {len(fallback_pages)} source page(s) for rejected crops.")
        for start in range(0,len(fallback_pages),12):
            if stop is not None and stop.is_set():return text,report,["Selective OCR cancelled."]
            pages=fallback_pages[start:start+12]
            with tempfile.TemporaryDirectory(prefix="marker-ocr-page-") as td:
                root=Path(td);crop=root/"pages.pdf";out=root/"out";out.mkdir()
                try:
                    full=[Region(i,"scan",tuple(doc[i].rect),"","Full-page fallback") for i in pages]
                    write_crop_pdf(doc,full,crop)
                    results=split_ocr_output(run_batch(crop,out),len(pages))
                    report["fallback_pages"]=report.get("fallback_pages",0)+len(pages)
                except Exception as exc:
                    issues.append(f"Selective OCR full-page retry failed: {exc}. Main text retained.")
                    for region in rejected:
                        if region.page in pages:issues.append(f"Page {region.page+1}: OCR {region.kind} candidate not safely matched; source retained ({region.source}).")
                    continue
                for page,page_md in zip(pages,results):
                    for region in (r for r in rejected if r.page==page):
                        helper=fallback_heading if region.kind=="heading" else fallback_word
                        new,change=helper(bodies[page],region,page_md)
                        if change:
                            bodies[page]=new
                            report["changes"].append({"page":page+1,"kind":region.kind,"bbox":[round(x,2) for x in region.box],"method":"full-page evidence"})
                            report["accepted_regions"]+=1
                            emit(f"Page {page+1}: OCR {region.kind} accepted from full page: {change['before']} -> {change['after']}")
                        else:
                            issues.append(f"Page {page+1}: OCR {region.kind} candidate not safely matched; source retained ({region.source}).")
        # A split scanned page is accepted all-or-nothing, in left-right order.
        for page,results in scan_results.items():
            expected=[r for r in regions if r.page==page and r.kind=="scan"]
            if len(results)!=len(expected):issues.append(f"Page {page+1}: incomplete OCR crops; source retained.");continue
            results.sort(key=lambda pair:pair[0].group)
            recovered="\n\n".join(x.strip() for _,x in results)
            # When no text existed, an empty placeholder is safe to replace.
            old=expected[0].source
            if all(valid_scan(x,"") for _,x in results) and valid_scan(recovered,old):
                bodies[page]="\n\n"+recovered+"\n\n"
                report["accepted_regions"]+=len(results)
                report["changes"].append({"page":page+1,"kind":"scan","regions":len(results),"reading_order":"left-to-right" if len(results)>1 else "unsplit; verify layout"})
                emit(f"Page {page+1}: OCR text recovered from {len(results)} image region(s).")
                if len(results)==1:issues.append(f"Page {page+1}: image-only OCR without a confirmed gutter; verify reading order.")
            else:issues.append(f"Page {page+1}: OCR result not suitable for safe replacement; source retained.")
    output=[text[:matches[0].start()]] if matches else [text]
    for m,b in zip(matches,bodies):output.extend([m.group(),b])
    emit(f"Selective OCR: {report['accepted_regions']}/{report['attempted_regions']} regions accepted.")
    return "".join(output),report,issues
