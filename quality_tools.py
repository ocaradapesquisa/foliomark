"""Conservative, local PDF-to-Markdown audit. No language model or external dictionary."""
from dataclasses import dataclass
from collections import Counter
from difflib import SequenceMatcher
import re
import statistics
import unicodedata

WORD=re.compile(r"[^\W_]+(?:['’][^\W_]+)*",re.UNICODE)
BOLD,ITALIC,UNDER,SUP,SUB=1,2,4,8,16
# Ignore markup syntax, and never edit code, URLs, links, image links, tables or HTML blocks.
PROTECTED=re.compile(r"```[^\n]*\n[\s\S]*?(?:^```[^\n]*$|\Z)|~~~[^\n]*\n[\s\S]*?(?:^~~~[^\n]*$|\Z)|`+[^`\n]+`+|!?\[[^\]\n]*\]\([^\n)]*\)|<[^>\n]+>|https?://[^\s<>]+|(?m:^[ \t]*\|.*$)|(?m:^(?: {4}|\t).*$)",re.M)
EMPH=re.compile(r"(?<![\\*])\*{1,3}[^*\n]+\*{1,3}|(?<![\\\w_])_{1,3}[^_\n]+_{1,3}(?![\w_])|<(?:strong|b|em|i|u|sup|sub)\b[^>]*>.*?</(?:strong|b|em|i|u|sup|sub)>",re.I)
STYLE_TAG=re.compile(r"</?(?:strong|b|em|i|u|sup|sub)\b[^>]*>",re.I)

def key(s):
    return unicodedata.normalize("NFKC",s).casefold().replace("’","'")

@dataclass
class Token:
    text:str
    start:int=0
    end:int=0
    style:int=0
    line:int=-1
    # Whether a real whitespace separator preceded this word in the original PDF line.
    space_before:bool=False
    size:float=0.0
    parts:tuple=()
    @property
    def k(self):return key(self.text)

@dataclass
class RefLine:
    text:str
    tokens:list
    box:tuple
    size:float

def protected_ranges(text):
    return [(m.start(),m.end()) for m in PROTECTED.finditer(text)]

def overlaps(a,b,regions):
    return any(a<y and b>x for x,y in regions)

def md_tokens(text):
    # Build visible-text projection with offsets into the original. Inline
    # style tags are transparent (x<sup>2</sup> is still x2); other syntax
    # is masked to avoid joining words across links/URLs.
    masks=re.compile(r"<[^>\n]+>|https?://[^\s<>]+|\]\([^\n)]*\)")
    chunks=[]; offsets=[]; pos=0
    for match in masks.finditer(text):
        start,end=match.span()
        chunks.append(text[pos:start]);offsets.extend(range(pos,start))
        if not STYLE_TAG.fullmatch(match.group()):
            chunks.append(" ");offsets.append(start)
        pos=end
    chunks.append(text[pos:]);offsets.extend(range(pos,len(text)))
    visible="".join(chunks)
    return [Token(m.group(),offsets[m.start()],offsets[m.end()-1]+1) for m in WORD.finditer(visible)]

def seq(ts):return [t.k for t in ts]

def underline_segments(page):
    """Only short horizontal thin rules near text baselines; not full table grids."""
    found=[]
    try:
        for d in page.get_drawings():
            if (d.get("width") or 0)>2.0:continue
            for item in d.get("items",[]):
                if item[0]=="l":
                    a,b=item[1],item[2]
                    if abs(a.y-b.y)<.7 and abs(a.x-b.x)>2:
                        found.append((min(a.x,b.x),max(a.x,b.x),(a.y+b.y)/2,False))
                elif item[0]=="re":
                    r=item[1]
                    if r.height<=1.5 and r.width>2:found.append((r.x0,r.x1,(r.y0+r.y1)/2,False))
    except Exception:
        pass
    try:
        for annot in page.annots() or ():
            if annot.type[1]!="Underline":continue
            vertices=annot.vertices or []
            for i in range(0,len(vertices)-3,4):
                pts=vertices[i:i+4]
                found.append((min(p[0] for p in pts),max(p[0] for p in pts),max(p[1] for p in pts),True))
    except Exception:
        pass
    return found

def reference_lines(page, geometry, excluded, gutter, need_under=True):
    """Use the original page, not the redacted copy. Keep each original line's
    text and font flags, independent of Markdown converter output."""
    import pymupdf
    edge_words=[w for j in excluded for w in geometry.linhas[j]]
    segments=underline_segments(page) if need_under else []
    lines=[]
    raw=page.get_text("rawdict",flags=pymupdf.TEXTFLAGS_TEXT)
    for block in raw.get("blocks",[]):
      for line in block.get("lines",[]):
        bbox=tuple(line["bbox"])
        if abs(line.get("dir",(1,0))[1])>.1:continue
        spans=line.get("spans",[])
        if not spans:continue
        # Reference body baseline is the largest span, not an exponent.
        base=max(spans,key=lambda s:s.get("size",0))
        base_y=base.get("origin",(0,0))[1]; base_size=base.get("size",1)
        chars=[]; styles=[]; sizes=[]
        for span in spans:
            flags=span.get("flags",0); font=span.get("font","").lower()
            size=span.get("size",base_size); sy=span.get("origin",(0,base_y))[1]
            style=(BOLD if flags&16 or re.search(r"bold|black|demi|semibold",font) else 0)|(ITALIC if flags&2 or re.search(r"italic|oblique",font) else 0)
            if flags&1 or size<.83*base_size and sy<base_y-.14*base_size:style|=SUP
            elif size<.83*base_size and sy>base_y+.12*base_size:style|=SUB
            for c in span.get("chars",[]):
                x0,y0,x1,y1=c["bbox"]; cx=(x0+x1)/2; cy=(y0+y1)/2
                if any(w[0]-.4<=cx<=w[2]+.4 and w[1]-.4<=cy<=w[3]+.4 for w in edge_words):continue
                ch=c["c"]; bits=style
                if ch.strip() and need_under:
                    # A rule must overlap this glyph, stay within the line's horizontal
                    # extent, and sit within a tight band near its baseline.
                    for a,b,y,annotation in segments:
                        if min(x1,b)-max(x0,a)<max(.2,(x1-x0)*.55):continue
                        if annotation and y0<=y<=y1+size*.45 or (not annotation and
                            -size*.04<=y-sy<=size*.27 and a>=bbox[0]-size*.5 and b<=bbox[2]+size*.5):
                            bits|=UNDER;break
                chars.append(ch);styles.extend([bits]*len(ch));sizes.extend([size]*len(ch))
        text="".join(chars)
        words=[]
        for m in WORD.finditer(text):
            fl=styles[m.start():m.end()]
            bits=fl[0] if fl and all(f==fl[0] for f in fl) else 0
            words.append(Token(m.group(),m.start(),m.end(),bits,-1,
                               bool(m.start() and text[m.start()-1].isspace()),
                               max(sizes[m.start():m.end()],default=base_size),tuple(fl)))
        if words:lines.append(RefLine(text,words,bbox,base_size))
    # Sort two visually independent columns by their center, leaving true
    # spanning headings before the column text. For ambiguous layouts,
    # the audit refuses automatic editing if ordered alignment is low.
    midpoint=gutter
    def order(l):
        x0,y0,x1,y1=l.box
        if midpoint is None:return (0,round(y0,1),x0)
        if x0<midpoint-12 and x1>midpoint+12:
            return (-1 if y0<page.rect.height*.12 else 1,round(y0,1),x0)
        return (0 if (x0+x1)/2<midpoint else 2,round(y0,1),x0)
    lines.sort(key=order)
    for i,l in enumerate(lines):
        for t in l.tokens:t.line=i
    return lines

def occurrences(hay,needle):
    if not needle:return 0
    return sum(hay[i:i+len(needle)]==needle for i in range(len(hay)-len(needle)+1) if hay[i]==needle[0])

def apply_edits(text,edits):
    for a,b,value in sorted(edits,reverse=True):
        text=text[:a]+value+text[b:]
    return text

def remove_duplicate_lines(text,ref):
    """Only remove a complete duplicate numbered list item/paragraph, when the
    original has exactly one occurrence and a previous copy remains in MD."""
    r=seq(ref); w=seq(md_tokens(text)); edits=[]
    protected=protected_ranges(text)
    for m in re.finditer(r"(?m)^[ \t]*\d{1,4}[.)][ \t]+[^\n]+$",text):
        if overlaps(m.start(),m.end(),protected):continue
        q=seq(md_tokens(m.group()))
        if len(q)<4 or len(q)>30:continue
        if occurrences(r,q)!=1 or occurrences(w,q)!=2:continue
        if occurrences(seq(md_tokens(text[:m.start()])),q)!=1:continue
        # Do not remove a list line containing additional numbered items.
        if re.search(r"\s\d{1,4}[.)]\s",m.group().strip()):continue
        edits.append((m.start(),m.end(),""))
    # Repeated complete prose paragraph in the output, never an in-text quote.
    seen=set()
    for m in re.finditer(r"(?:\A|\n\n)([^\n][\s\S]*?)(?=\n\n|\Z)",text):
        a,b=m.span(1); line=m[1]
        if "\n" in line or re.match(r"\s*(?:\d+[.)]|[#>*+-])\s",line):continue
        if overlaps(a,b,protected):continue
        q=seq(md_tokens(line)); qk=re.sub(r"\s+"," ",line).strip()
        if 12<=len(q)<=100 and qk in seen and occurrences(r,q)==1 and occurrences(w,q)==2:
            edits.append((a,b,""))
        seen.add(qk)
    return apply_edits(text,edits),len(edits)

def matching(r,m):
    return SequenceMatcher(None,seq(r),seq(m),autojunk=False)

def repair_joins(text,ref):
    """Restore only an explicit whitespace between two PDF words on one
    physical line, surrounded by matching context. Never fix numbers or hyphens."""
    m=md_tokens(text); align=matching(ref,m); edits=[]
    protected=protected_ranges(text)
    originals=set(seq(ref))
    ops=align.get_opcodes()
    for k,(kind,a,b,c,d) in enumerate(ops):
        if kind!="replace" or b-a!=2 or d-c!=1:continue
        r1,r2=ref[a:b]; out=m[c]
        if r1.line!=r2.line or not r2.space_before:continue
        # Require a visible word separator, not OCR fragments or split numbers.
        if not (len(r1.text)>=2 and len(r2.text)>=2 and r1.text.replace("’","").replace("'","").isalpha() and r2.text.isalpha()):continue
        if out.k!=r1.k+r2.k or len(out.text)!=len(r1.text)+len(r2.text):continue
        # A name or a compound found intact elsewhere is not a safe split.
        if out.text[0].isupper() or out.k in originals:continue
        if k==0 or k==len(ops)-1:continue
        pre,post=ops[k-1],ops[k+1]
        if pre[0]!="equal" or post[0]!="equal" or min(pre[2]-pre[1],post[2]-post[1])<2:continue
        if overlaps(out.start,out.end,protected):continue
        cut=out.start+len(r1.text)
        edits.append((cut,cut," "))
    return apply_edits(text,edits),len(edits)

def repair_lists(text,lines):
    """Split joined numbered entries only if sequential entries are confirmed
    by physical PDF line starts and exact first words."""
    anchors={}
    for l in lines:
        m=re.match(r"\s*(\d{1,4})[.)]\s+(.+)",l.text)
        if not m:continue
        q=seq(md_tokens(m[2]))[:3]
        if len(q)>=2:anchors.setdefault(m[1],[]).append(q)
    if len(anchors)<4:return text,0
    protected=protected_ranges(text); edits=[]
    for m in re.finditer(r"(?m)[ \t]+(\d{1,4})([.)])[ \t]+(?=\S)",text):
        if overlaps(m.start(),m.end(),protected):continue
        n=m[1]; prev=str(int(n)-1)
        if len(anchors.get(n,[]))!=1 or prev not in anchors:continue
        line_start=text.rfind("\n",0,m.start())+1
        earlier=text[line_start:m.start()]
        if not re.search(r"(?:^|\s)"+re.escape(prev)+r"[.)]\s",earlier):continue
        q=anchors[n][0]
        if seq(md_tokens(text[m.end():m.end()+150]))[:len(q)]!=q:continue
        edits.append((m.start(),m.start(1),"\n\n"))
    return apply_edits(text,edits),len(edits)

def restore_styles(text,ref,options):
    """Add source-confirmed styles only to context-aligned whole words. Preserve
    existing styles, code, table cells, links and HTML spans unchanged."""
    m=md_tokens(text); align=matching(ref,m)
    protected=protected_ranges(text)
    emphasized=[(x.start(),x.end()) for x in EMPH.finditer(text)]
    already_special={flag:[m.span() for m in re.finditer(r"<"+tag+r"\b[^>]*>[^\n]*?</"+tag+r">",text,re.I)] for flag,tag in [(UNDER,"u"),(SUP,"sup"),(SUB,"sub")]}
    # Respect existing emphasis; only add source-evidenced special styles inside it.
    allowed=(BOLD if options.get("bold",True) else 0)|(ITALIC if options.get("italic",True) else 0)|(UNDER if options.get("underline",True) else 0)|((SUP|SUB) if options.get("scripts",True) else 0)
    candidates=[]; mixed_edits=[]
    def wrap(value,bits):
        if bits&SUP:value="<sup>"+value+"</sup>"
        elif bits&SUB:value="<sub>"+value+"</sub>"
        if bits&UNDER:value="<u>"+value+"</u>"
        if bits&ITALIC:value="<em>"+value+"</em>"
        if bits&BOLD:value="<strong>"+value+"</strong>"
        return value
    for tag,a,b,c,d in align.get_opcodes():
        if tag!="equal" or b-a<3:continue
        for j in range(b-a):
            p,q=ref[a+j],m[c+j]; bits=p.style&allowed
            if overlaps(q.start,q.end,protected):continue
            inside_emph=overlaps(q.start,q.end,emphasized)
            local_allowed=allowed if not inside_emph else allowed&(UNDER|SUP|SUB)
            for flag,ranges in already_special.items():
                if overlaps(q.start,q.end,ranges):local_allowed &= ~flag
            bits=p.style&local_allowed
            if p.parts and len(p.parts)==len(q.text) and p.text==q.text and len(set(p.parts))>1 and any(f&(SUP|SUB)&local_allowed for f in p.parts):
                pieces=[]; start=0
                for k in range(1,len(p.parts)+1):
                    if k==len(p.parts) or (p.parts[k]&local_allowed)!=(p.parts[start]&local_allowed):
                        pieces.append(wrap(q.text[start:k],p.parts[start]&local_allowed));start=k
                mixed_edits.append((q.start,q.end,"".join(pieces)));continue
            if not bits:continue
            if not q.text.isalpha() and not (bits&(SUP|SUB) and q.text.isdecimal()):continue
            # No Markdown decorations in list digits, raw URLs, or embedded tokens.
            if q.start and text[q.start-1]=="#":continue
            candidates.append((q.start,q.end,bits))
    groups=[]
    for a,b,bits in candidates:
        if groups and groups[-1][2]==bits and re.fullmatch(r"[ \t]+",text[groups[-1][1]:a]):
            groups[-1]=(groups[-1][0],b,bits)
        else:groups.append((a,b,bits))
    edits=list(mixed_edits)
    for a,b,bits in groups:
        value=text[a:b]
        # HTML for added styles avoids collision with adjacent Markdown delimiters.
        edits.append((a,b,wrap(value,bits)))
    return apply_edits(text,edits),len(edits)

def restore_headings(text,lines):
    """Promote a standalone exact, visibly larger source line only. No inferred titles."""
    sizes=[l.size for l in lines if len(l.tokens)>=5]
    if len(sizes)<4:return text,0
    body=statistics.median(sizes); edits=[]
    eligible={tuple(seq(l.tokens)) for l in lines if l.size>=body*1.32 and 2<=len(l.tokens)<=16}
    for m in re.finditer(r"(?m)^[^\n]+$",text):
        v=m.group().strip(); q=tuple(seq(md_tokens(v)))
        if q in eligible and not re.match(r"\s*(?:[#>|*+-]|\d+[.)])",v) and not overlaps(m.start(),m.end(),protected_ranges(text)):
            edits.append((m.start(),m.start(),"## "))
    return apply_edits(text,edits),len(edits)

def audit_page(text,lines,options):
    ref=[t for l in lines for t in l.tokens]
    stats={"duplicates":0,"joins":0,"lists":0,"styles":0,"headings":0}
    if len(ref)<8:return text,stats,None,"insufficient text layer for cross-validation"
    m=md_tokens(text)
    if len(ref)>7000 or len(m)>7000:return text,stats,None,"very large page; detailed validation skipped"
    align=matching(ref,m)
    before=align.ratio()
    # Avoid touching a badly aligned page (tables, exotic layout, OCR).
    if before<.90:return text,stats,(before,before),"content or reading order differs; no automatic repair"
    if options.get("autofix",True):
        text,stats["duplicates"]=remove_duplicate_lines(text,ref)
        text,stats["joins"]=repair_joins(text,ref)
        if options.get("lists",True):text,stats["lists"]=repair_lists(text,lines)
    if options.get("headings",True):text,stats["headings"]=restore_headings(text,lines)
    if options.get("restore",True):
        text,stats["styles"]=restore_styles(text,ref,options)
    after=matching(ref,md_tokens(text)).ratio()
    warning=None
    if after<.985:warning="residual differences; verify text, hyphens and reading order"
    else:
        got=md_tokens(text); residual=matching(ref,got); examples=[]
        for tag,a,b,c,d in residual.get_opcodes():
            if tag!="equal" and 0<max(b-a,d-c)<=5:
                old=" ".join(t.text for t in ref[a:b]) or "∅"
                new=" ".join(t.text for t in got[c:d]) or "∅"
                if old!=new:examples.append(f"{old} / {new}")
            if len(examples)>=3:break
        if examples:warning="Differences retained for review (PDF / MD): "+"; ".join(examples)
    return text,stats,(before,after),warning

def audit_document(source,text,options,emit,cancel=None):
    """Cross-check only native page markers with exact physical sequence.
    Preserve the original Markdown if any single-page audit raises."""
    from pdf_tools import MARKERS,detect_columns,get_lines
    from layout_tools import analyze_layout,edge_plan,safe_gutter
    from structure_tools import analyze as analyze_structure, render as render_structure
    from pdf_tools import words
    from line_refine import known_hyphens, restore_known_hyphens
    import pymupdf
    matches=list(MARKERS.finditer(text))
    issues=[]
    with pymupdf.open(source) as doc:
        if [int(m[1]) for m in matches]!=list(range(len(doc))):
            return text,["Cross-validation skipped: page markers do not match physical pages."]
        cached=options.get("_analysis_cache")
        geometry,heads,feet,folios=cached[0] if cached else analyze_layout(doc)
        parts=[text[:matches[0].start()]] if matches else [text]
        total=Counter()
        compounds=known_hyphens(doc) if options.get("autofix",True) and options.get("engine")=="PyMuPDF4LLM" else set()
        for i,m in enumerate(matches):
            if cancel is not None and cancel.is_set():return text,["Cross-validation cancelled."]
            end=matches[i+1].start() if i+1<len(matches) else len(text)
            original=text[m.end():end]
            try:
                p=geometry[i]; top,bottom=edge_plan(p,heads[i],feet[i],folios[i])
                excluded=(set() if options.get("headers") else top)|(set() if options.get("footers") else bottom)
                # If the source has separate columns but no clean splitting gutter,
                # use a geometric reference only if the independent detector agrees.
                gutter=safe_gutter(p,top|bottom)
                if options.get("engine")=="PyMuPDF4LLM":
                    plan=cached[1][i] if cached else analyze_structure(doc[i],p,gutter)
                    if plan and plan.reason and (options.get("no_images",True) or plan.scan):
                        reference=words(render_structure(doc[i],plan,p,top,bottom,options.get("headers",False),options.get("footers",False)))
                        converted_words=words(original)
                        coverage=sum((Counter(reference)&Counter(converted_words)).values())/max(1,len(reference))
                        emit(f"Page {i+1}: structural output retained; reference word coverage {coverage:.2%}; independent OCR audit can review lexical differences.")
                        if coverage<.95:
                            issues.append(f"Page {i+1}: structural source correspondence is low; review reading order and content.")
                            if "_risk_pages" in options:options["_risk_pages"].add(i+1)
                        parts.extend([m.group(),original])
                        continue
                if gutter is None and detect_columns(get_lines(doc[i]),doc[i].rect):gutter=doc[i].rect.width/2
                lines=reference_lines(doc[i],p,excluded,gutter,options.get("underline",True) and options.get("restore",True))
                converted,stats,score,warning=audit_page(original,lines,options)
                if compounds and score and score[0]>=.90:
                    converted,hyphen_edits=restore_known_hyphens(doc[i],converted,compounds)
                    total["hyphens"]+=len(hyphen_edits)
                    for edit in hyphen_edits:
                        emit(f"Page {i+1}: source-confirmed hyphen {edit['before']!r} -> {edit['after']!r}.")
                note=""
                if score:note=f" | alignment {score[0]*100:.2f}% → {score[1]*100:.2f}%"
                if any(stats.values()):
                    emit(f"Page {i+1}: duplicates {stats['duplicates']}, spaces {stats['joins']}, list items {stats['lists']}, styles {stats['styles']}, headings {stats['headings']}{note}")
                elif score:emit(f"Page {i+1}: validation{note}")
                if warning:issues.append(f"Page {i+1}: {warning}.")
                if score and score[0]<.90 and "_risk_pages" in options:options["_risk_pages"].add(i+1)
                total.update(stats)
                # Small, explicitly marked bottom-of-page note candidates (diagnostic only).
                if options.get("notes",True) and lines:
                    median=statistics.median(l.size for l in lines)
                    if any(l.box[1]>doc[i].rect.height*.72 and l.size<median*.83 and re.match(r"\s*(?:\*|†|‡|\d+[.)])",l.text) for l in lines):
                        emit(f"Page {i+1}: possible footnotes; content retained without renumbering.")
            except Exception as exc:
                converted=original
                issues.append(f"Page {i+1}: cross-validation failed ({exc}); engine output retained.")
            parts.extend([m.group(),converted])
        emit("Cross-validation: "+", ".join(f"{total[k]} {label}" for k,label in [("duplicates","duplicates removed"),("joins","spaces restored"),("lists","list items separated"),("styles","styled spans restored"),("headings","headings identified"),("hyphens","source-confirmed hyphens")])+".")
    return "".join(parts),issues

def strip_html_styles(text,options):
    tags=[]
    if not options.get("bold",True):tags.extend(["strong","b"])
    if not options.get("italic",True):tags.extend(["em","i"])
    if not options.get("underline",True):tags.append("u")
    if not options.get("scripts",True):tags.extend(["sup","sub"])
    if not tags:return text
    pattern=re.compile(r"</?(?:"+"|".join(tags)+r")\b[^>]*>",re.I)
    # Leave fenced/inline code and literal escaped constructs unchanged.
    code=re.compile(r"```[^\n]*\n[\s\S]*?(?:^```[^\n]*$|\Z)|~~~[^\n]*\n[\s\S]*?(?:^~~~[^\n]*$|\Z)|`+[^`\n]+`+|(?m:^(?: {4}|\t).*$)",re.M)
    ranges=[m.span() for m in code.finditer(text)]
    return apply_edits(text,[(m.start(),m.end(),"") for m in pattern.finditer(text) if not overlaps(m.start(),m.end(),ranges)])
