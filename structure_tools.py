"""Page-local structural recovery before Markdown conversion.

Use source geometry, not a language model. Route only clearly affected pages
through a line/span renderer. No rewriting of the user's PDF or global
replacement of identical phrases. Ambiguous content is retained for review.
"""
from dataclasses import dataclass
from collections import defaultdict
from difflib import SequenceMatcher
import re
import statistics
import pymupdf


@dataclass
class Line:
    box: tuple
    spans: list
    block: int
    text: str
    size: float

    @property
    def mid(self):
        return (self.box[1]+self.box[3])/2


def key(text):
    return re.sub(r"[^\w]+", "", text.casefold())


def line_from(spans, block):
    return Line((min(s["bbox"][0] for s in spans),min(s["bbox"][1] for s in spans),
                 max(s["bbox"][2] for s in spans),max(s["bbox"][3] for s in spans)),
                spans,block,"".join(s["text"] for s in spans).strip(),
                max(s["size"] for s in spans))


def source_lines(page):
    result=[]
    data=page.get_text("dict",flags=pymupdf.TEXTFLAGS_TEXT)
    for n,b in enumerate(data.get("blocks",[])):
        rows=[]
        for l in b.get("lines",[]):
            if abs(l.get("dir",(1,0))[1])>.1:continue
            spans=l.get("spans",[])
            if not spans or not "".join(s["text"] for s in spans).strip():continue
            line=line_from(spans,n)
            # Adjacent pieces of a title or line in the same PDF block may
            # be separate dict lines. Never merge across a wide column gap.
            if rows:
                prev=rows[-1]
                gap=line.box[0]-prev.box[2]
                if abs(prev.mid-line.mid)<min(prev.size,line.size)*.22 and -.5<=gap<=max(prev.size,line.size)*2.2:
                    if prev.spans[-1]["text"][-1:].strip() and line.spans[0]["text"][:1].strip() and gap>max(prev.size,line.size)*.18:
                        spacer=dict(prev.spans[-1],text=" ")
                        rows[-1]=line_from(prev.spans+[spacer]+line.spans,n)
                    else:rows[-1]=line_from(prev.spans+line.spans,n)
                    continue
            rows.append(line)
        result.extend(rows)
    return result


def same_location(a,b):
    aa,bb=a.box,b.box
    ha,hb=aa[3]-aa[1],bb[3]-bb[1];wa,wb=aa[2]-aa[0],bb[2]-bb[0]
    if min(ha,hb,wa,wb)<=0:return False
    v=max(0,min(aa[3],bb[3])-max(aa[1],bb[1]))
    h=max(0,min(aa[2],bb[2])-max(aa[0],bb[0]))
    return v/min(ha,hb)>.80 and h/min(wa,wb)>.86 and min(wa,wb)/max(wa,wb)>.68


def deduplicate(lines):
    """Detect a repeated layer by many spatially coincident matching lines.
    Removing one repeated phrase elsewhere is never allowed."""
    buckets=defaultdict(list); exact=[]; near=[]
    for line in lines:
        y=round(line.mid/4)
        matches=[v for k in (y-1,y,y+1) for v in buckets[k] if same_location(line,v)]
        match=next((v for v in matches if key(line.text)==key(v.text)),None)
        if match is not None:exact.append((line,match))
        else:
            match=next((v for v in matches if len(key(line.text))>=12 and
                        SequenceMatcher(None,key(line.text),key(v.text),autojunk=False).ratio()>=.73),None)
            if match is not None:near.append((line,match))
        if match is None:buckets[y].append(line)
    confirmed=len(exact)>=6 and (len(exact)+len(near))>=len(lines)*.23
    if not confirmed:return lines,0,0
    # Where geometrically identical alternate readings differ, use the first
    # layer as the anchor; the independent OCR stage checks pixels.
    removed={id(a) for a,_ in exact+near}
    keep=[l for l in lines if id(l) not in removed]
    # A full duplicate layer can have a corrupted heading differing too much
    # lexically. Only after layer confirmation, collapse same-location lines.
    final=[]; ambiguous=0; buckets=defaultdict(list)
    for line in keep:
        y=round(line.mid/4)
        matches=[v for k in (y-1,y,y+1) for v in buckets[k] if same_location(line,v)]
        if matches:
            ambiguous+=1
        else:
            final.append(line);buckets[y].append(line)
    return final,len(removed)+ambiguous,len(near)+ambiguous


def detect_gutter(lines,page):
    """Independent line geometry, including a center rule or spanning title.
    Require substantial, horizontally separate and vertically overlapping text
    on both sides; prose spanning the middle rejects the hypothesis."""
    r=page.rect; w=r.width; h=r.height
    pool=[l for l in lines if len(key(l.text))>=12 and l.box[1]>h*.035 and l.box[3]<h*.965]
    if len(pool)<12:return None
    candidates=[]
    for k in range(40,61):
        x=r.x0+w*k/100
        left=[l for l in pool if l.box[2]<=x+w*.010 and l.box[0]<x-w*.17]
        right=[l for l in pool if l.box[0]>=x-w*.010 and l.box[2]>x+w*.17]
        cross=[l for l in pool if l.box[0]<x-w*.012 and l.box[2]>x+w*.012]
        n=min(len(left),len(right))
        if n<6 or n<max(len(left),len(right))*.22 or len(cross)>max(2,len(pool)*.045):continue
        v=min(max(l.box[3] for l in left),max(l.box[3] for l in right))-max(min(l.box[1] for l in left),min(l.box[1] for l in right))
        if v<h*.23:continue
        # Allow a centered rule or slight OCR coordinate drift. Choose the
        # gap between the actual text edges, not just the page midpoint.
        le=sorted(l.box[2] for l in left); re_=sorted(l.box[0] for l in right)
        cut=max(le[int((len(le)-1)*.96)], min(x,re_[int((len(re_)-1)*.04)]))
        candidates.append((len(cross),-n,abs(cut-(r.x0+w/2)),cut))
    return min(candidates)[-1] if candidates else None


def visual_gutter(page,estimate):
    """Verify a geometric split on image pixels, ignoring top/bottom furniture.
    A thin printed center rule is allowed beside a blank strip."""
    pix=page.get_pixmap(matrix=pymupdf.Matrix(.9,.9),colorspace=pymupdf.csGRAY,alpha=False)
    w,h=pix.width,pix.height
    if w*h>4_000_000 or w<100 or h<100:return None
    top,bot=int(h*.075),int(h*.915);height=max(1,bot-top)
    cx=round(estimate*w/page.rect.width);radius=max(4,round(w*.024))
    values={}
    data=pix.samples
    for x in range(max(0,cx-radius),min(w,cx+radius+1)):
        values[x]=sum(data[y*w+x]<170 for y in range(top,bot))/height
    candidates=[(abs(x-cx),v+values[x+1],x) for x,v in values.items()
                if x+1 in values and max(v,values[x+1])<=.035]
    if not candidates:return None
    return (min(candidates)[2]+.5)*page.rect.width/w


def ordered_groups(lines,gutter,page):
    if gutter is None:return [sorted(lines,key=lambda l:(round(l.mid,1),l.box[0]))]
    left=[];right=[];wide=[]
    w=page.rect.width
    for l in lines:
        a,_,b,_=l.box
        if a<gutter-w*.025 and b>gutter+w*.025:wide.append(l)
        elif (a+b)/2<gutter:left.append(l)
        else:right.append(l)
    groups=[]
    for l in sorted(wide,key=lambda l:l.mid):
        for col in (left,right):
            before=[v for v in col if v.mid<l.mid-2]
            if before:groups.append(sorted(before,key=lambda v:(v.mid,v.box[0])))
            col[:]=[v for v in col if v.mid>=l.mid-2]
        groups.append([l])
    for col in (left,right):
        if col:groups.append(sorted(col,key=lambda v:(v.mid,v.box[0])))
    return groups


def same_row(lines):
    rows=[]
    for l in sorted(lines,key=lambda l:(l.mid,l.box[0])):
        if rows and abs(rows[-1][0].mid-l.mid)<min(l.size,rows[-1][0].size)*.30:rows[-1].append(l)
        else:rows.append([l])
    return [sorted(row,key=lambda l:l.box[0]) for row in rows]


def toc_entries(lines,page,removed=None):
    """Explicit, dense dot-leader index with actual right-aligned folios.
    Do not infer missing numbers or discard words from an uncertain entry."""
    discarded=[]
    rows=same_row(lines)
    if len(rows)<9:return None
    first=rows[0]
    heading=" ".join(x.text for x in first).strip()
    if not re.search(r"\b(?:contents|sum[aá]rio|índice|inhaltsverzeichnis|sommaire|indice)\b",heading,re.I):return None
    if first[0].box[1]>page.rect.height*.16:return None
    result=[];good=0
    for row in rows[1:]:
        s=" ".join(x.text for x in row)
        m=re.search(r"(?<!\w)(\d{1,4}|[ivxlcdm]{1,8})\s*$",s,re.I)
        if not m or not re.search(r"\.{3,}",s[:m.start()]) or row[-1].box[2]<page.rect.width*.78:
            # A lone broken quote/guillemet well below the contents rows is
            # scan debris, not an entry. Retain actual words and footnote marks.
            if re.fullmatch(r"[«»]{1,2}",s.strip()) and row[0].box[1]>page.rect.height*.92:
                discarded.append(s);continue
            result.append((s,""));continue
        entry=s[:m.start()].strip()
        # Strip a dot-leader ONLY when the suffix is exclusively dots/space.
        # Unexpected glyphs between leaders remain as source evidence.
        leader=re.search(r"\.{3,}",entry)
        if leader:
            tail=entry[leader.start():]
            # A single stray glyph surrounded by printed dot leaders is
            # spatially inside the leader zone, not part of the entry title.
            glyphs=re.sub(r"[.\s]","",tail)
            if (len(glyphs)==1 and re.fullmatch(r"[A-Za-zÀ-ÿ\-–—«»]",glyphs)
                    and re.search(r"\.{3,}\s*"+re.escape(glyphs)+r"\s*\.{3,}",tail)):
                discarded.append(glyphs);entry=entry[:leader.start()].rstrip()
        entry=entry.rstrip(" .")
        entry=re.sub(r"\.{3,}"," ",entry)
        entry=re.sub(r"\s+"," ",entry).strip()
        result.append((entry,m.group(1)));good+=1
    if good<8 or good<len(rows[1:])*.86:return None
    if removed is not None:removed.extend(discarded)
    return heading,result


def is_full_scan(page):
    try:
        area=max(1,page.rect.get_area())
        return max(((pymupdf.Rect(x["bbox"])&page.rect).get_area()/area for x in page.get_image_info()),default=0)>=.70
    except Exception:return False


@dataclass
class Structure:
    lines:list
    gutter:float|None
    removed:int
    ambiguous:int
    toc:object
    reason:str
    scan:bool
    visual:bool=False
    toc_artifacts:tuple=()
    bibliography:object=None


def bibliographic_rows(page,geometry):
    """Recognize an explicit list of editions/works and a stable trailing year
    column. Retain every physical row; do not guess associations across rows.
    A title plus city plus year on one baseline stays together."""
    if geometry is None:
        from layout_tools import Pagina
        geometry=Pagina(page)
    if len(geometry.linhas)<12:return None
    # Include split headings and running headings, but never search the body.
    heading=" ".join(geometry.textos[:3]).casefold()
    if not (re.search(r"\b(?:bibliograph\w*|works cited|references)\b",heading)
            or re.search(r"\beditions\b",heading) and re.search(r"\b(?:works|quoted|referred)\b",heading)):
        return None
    candidates={}
    for j,ws in enumerate(geometry.linhas):
        if len(ws)<2:continue
        last=ws[-1];value=last[4].strip()
        if not re.fullmatch(r"(?:1[4-9]\d{2}|20\d{2})(?:[-–]\d{2,4})?['.,;]?",value):continue
        # A stable right-edge column, spatially separated from entry text.
        if last[2]<geometry.larg*.70 or ws[0][0]>geometry.larg*.60:continue
        gap=last[0]-ws[-2][2]
        if gap<max(geometry.larg*.008,(last[3]-last[1])*.25):continue
        candidates[j]=last
    if len(candidates)<8:return None
    tolerance=geometry.larg*.045
    center=max((v[2] for v in candidates.values()),key=lambda x:sum(abs(w[2]-x)<=tolerance for w in candidates.values()))
    aligned={j for j,w in candidates.items() if abs(w[2]-center)<=tolerance}
    if len(aligned)<8 or len(aligned)<len(candidates)*.70:return None
    # Reconstruct only the body of this clear list. Non-year rows are retained
    # in the original order with an empty year instead of guessed associations.
    return aligned

def render_bibliography(page,structure,geometry,top,bottom,headers,footers):
    excluded=(set() if headers else top)|(set() if footers else bottom)
    rows=[]; prefix=[]
    first=min(structure.bibliography)
    esc=lambda s:s.replace("|",r"\|").replace("\n"," ")
    for j,words in enumerate(geometry.linhas):
        if j in excluded:continue
        text=" ".join(w[4] for w in words).strip()
        if j<first:
            if text:prefix.append(text)
        elif j in structure.bibliography:
            rows.append((" ".join(w[4] for w in words[:-1]),words[-1][4]))
        elif text:
            rows.append((text,""))
    # Preserve even unpaired continuation lines and all source punctuation.
    title="\n\n".join(prefix)
    if title:title+="\n\n"
    return title+"| Entry and publication details | Year |\n| --- | ---: |\n"+"\n".join(f"| {esc(a)} | {esc(b)} |" for a,b in rows)

def analyze(page,p=None,old_gutter=None):
    raw=source_lines(page)
    scan=is_full_scan(page)
    lines,removed,ambiguous=deduplicate(raw) if scan else (raw,0,0)
    gutter=detect_gutter(lines,page)
    toc_artifacts=[]
    toc=toc_entries(lines,page,toc_artifacts) if gutter is None else None
    bibliography=bibliographic_rows(page,p) if not removed and not page.rotation else None
    if bibliography:gutter=None  # row-aligned bibliography is not independent prose columns
    reason=""
    if removed:reason="overlapping OCR layers"
    elif bibliography:reason="bibliographic rows with aligned publication years"
    elif toc:reason="dot-leader contents"
    elif scan and gutter is not None and (old_gutter is None or abs(old_gutter-gutter)>page.rect.width*.035):
        reason="independent two-column geometry"
    visual=False
    if reason and scan and gutter is not None and not page.rotation and not bibliography:
        found=visual_gutter(page,gutter)
        visual=found is not None
        if visual:gutter=found
        elif not removed:reason="" # do not route a structural split on weak image evidence
    if page.rotation:reason=""
    return Structure(lines,gutter,removed,ambiguous,toc,reason,scan,visual,tuple(toc_artifacts),bibliography)


def likely_running_header(page):
    """High-signal top running head in a two-column scan whose body is a
    continuation (starts lower-case), not a large chapter/section title."""
    if page.rotation or not is_full_scan(page):return False
    lines=source_lines(page)
    lines,_,_=deduplicate(lines)
    gutter=detect_gutter(lines,page)
    if gutter is None:return False
    lines=sorted(lines,key=lambda l:(l.mid,l.box[0]))
    if len(lines)<20:return False
    first=lines[0]; x0,y0,x1,y1=first.box;r=page.rect
    if y0>r.height*.04 or y1>r.height*.065 or x1-x0<r.width*.70:return False
    letters=[c for c in first.text if c.isalpha()]
    if len(first.text.split())<8 or sum(c.isupper() for c in letters)<len(letters)*.85:return False
    # Typical body font and uninterrupted prose beginning in mid-sentence.
    body=[l for l in lines[1:] if len(l.text.split())>=4 and l.box[1]>y1]
    if not body:return False
    typical=statistics.median(l.size for l in body)
    if not .65*typical<=first.size<=1.23*typical:return False
    left=[l for l in body if (l.box[0]+l.box[2])/2<gutter]
    if not left:return False
    opening=left[0]
    return opening.box[1]-y1>=.2*typical and bool(re.match(r"^[a-zà-ÿ]",opening.text.lstrip("“‘(")))

def is_folio_candidate(line,page):
    """A separate, short footer glyph can be a damaged printed folio.
    Never consider a TOC row or a body word at the edge of a paragraph."""
    a,b,c,d=line.box; r=page.rect
    t=line.text.strip()
    return b>r.height*.94 and c-a<r.width*.07 and abs((a+c)/2-r.width/2)<r.width*.10 and bool(re.fullmatch(r"[0-9IlisSBzZOlOo]{1,4}",t))


def excluded_line(line,edge_words):
    a,b,c,d=line.box
    return any(a<=((w[0]+w[2])/2)<=c and b<=((w[1]+w[3])/2)<=d for w in edge_words)


def styled_line(line,underlines):
    # Use actual span flags, not guessed visual styles. Underlining is based
    # on source drawing/annotation evidence; raster-only underlining is not inferred.
    out=[]; pending=None;buf=""
    def flush():
        nonlocal buf
        if not buf:return
        leading=buf[:len(buf)-len(buf.lstrip())];tail=buf[len(buf.rstrip()):]
        value=buf.strip()
        if value:
            for tag,on in zip(("strong","em","u","sup","sub"),pending):
                if on:value=f"<{tag}>{value}</{tag}>"
            out.append(leading+value+tail)
        else:out.append(buf)
        buf=""
    base=max(line.spans,key=lambda z:z["size"]); base_y=base.get("origin",(0,0))[1]; base_size=base["size"]
    for s in line.spans:
        flags=s.get("flags",0);font=s.get("font","").lower(); a,b,c,d=s["bbox"]; y=s.get("origin",(0,d))[1];size=s["size"]
        under=any(min(c,x2)-max(a,x1)>=.8*(c-a) and
                  ((annotation and b<=uy<=d+size*.45) or (not annotation and -.04*size<=uy-y<=.27*size))
                  for x1,x2,uy,annotation in underlines)
        sup=bool(flags&1 or (size<.83*base_size and y<base_y-.14*base_size))
        sub=bool(not sup and size<.83*base_size and y>base_y+.12*base_size)
        bits=(bool(flags&16 or re.search(r"bold|black|demi|semibold",font)),bool(flags&2 or re.search(r"italic|oblique",font)),under,sup,sub)
        if pending is not None and bits!=pending:flush()
        pending=bits;buf+=s["text"]
    flush()
    return "".join(out).strip()


def render(page,structure,geometry,top,bottom,headers=False,footers=False):
    if structure.bibliography:
        return render_bibliography(page,structure,geometry,top,bottom,headers,footers)
    if structure.toc:
        heading,rows=structure.toc
        esc=lambda s:s.replace("|",r"\|").replace("\n"," ")
        table_rows=[(a,b) for a,b in rows if b or len(a)>4]
        remainder=[a for a,b in rows if not b and len(a)<=4]
        return "# "+heading+"\n\n| Entry | Page |\n| --- | ---: |\n"+"\n".join(f"| {esc(a)} | {esc(b)} |" for a,b in table_rows)+("\n\n"+" ".join(remainder) if remainder else "")
    from quality_tools import underline_segments
    underlines=underline_segments(page)
    excluded=(set() if headers else top)|(set() if footers else bottom)
    edge_words=[w for j in excluded for w in geometry.linhas[j]]
    lines=[l for l in structure.lines if not excluded_line(l,edge_words) and (footers or not is_folio_candidate(l,page))]
    if not headers and lines and likely_running_header(page):
        first=min(structure.lines,key=lambda l:(l.mid,l.box[0]))
        if not geometry.protected_titles:lines=[l for l in lines if l is not first]
    groups=ordered_groups(lines,structure.gutter,page)
    body_sizes=[l.size for l in lines if len(l.text.split())>=5]
    typical=statistics.median(body_sizes) if body_sizes else 10
    result=[]
    for group in groups:
        # Figure lists are separate numbered items, never a prose paragraph.
        list_mode=sum(bool(re.match(r"^\d{1,3}\s*[.)]\s",l.text)) for l in group)>=5
        parts=[]; prev=None; current=""
        for l in group:
            raw=l.text; value=styled_line(l,underlines)
            standalone=(l.size>=typical*1.28 and len(raw.split())<=16 and l.box[1]<page.rect.height*.16)
            if standalone:
                if current:parts.append(current);current=""
                parts.append("## "+raw);prev=None;continue
            new_item=bool(re.match(r"^\d{1,3}\s*[.)]\s",raw))
            if list_mode and new_item:value=re.sub(r"^(\d{1,3})\s+([.)])\s",r"\1\2 ",value)
            gap= l.box[1]-prev.box[3] if prev else 0
            # Keep known blocks/paragraphs; wrapped lines are kept in the
            # same item, and true hyphens retained as source evidence.
            boundary=(prev is None or gap>typical*.65 or (list_mode and new_item)
                      or (not list_mode and prev.block!=l.block)
                      or (len(raw.split())<=2 and list_mode and not new_item and prev and gap>typical*.2))
            if boundary and current:parts.append(current);current=""
            if current:
                if current.endswith("-") and re.match(r"^[a-zà-ÿ]",raw):current+=value
                else:current+=" "+value
            else:current=value
            prev=l
        if current:parts.append(current)
        if parts:result.extend(parts)
    return "\n\n".join(result)
