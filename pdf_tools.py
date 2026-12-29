"""PDF diagnostics and page-marker validation; optional PyMuPDF dependency."""
from dataclasses import dataclass, field
import json
import datetime
from difflib import SequenceMatcher
import re
from collections import Counter
from pathlib import Path
from numeral_tools import roman_value,to_roman

MARKERS = re.compile(r"^\{(\d+)\}-{48}[ \t]*$", re.M)
DISPLAY_MARKERS = re.compile(r"^\[Página do PDF: (\d+)(?: \| [^\n]*)?\][ \t]*$", re.M)

@dataclass
class PDFInfo:
    count: int
    labels: list
    columns: list
    no_text: list
    texts: list
    printed: list = field(default_factory=list)
    metadata: dict = field(default_factory=dict)
    ordered: list = field(default_factory=list)
    structural: list = field(default_factory=list)
    analysis_cache: object = field(default=None, repr=False, compare=False)


def parse_rules(raw):
    """Manual anchor syntax: 2:48; 10:1; 12:- resumes automatic. A lone number means 1:number."""
    raw = raw.strip()
    if not raw:
        return {}
    if raw.isdecimal() or roman_value(raw) is not None:
        raw = "1:" + raw
    rules = {}
    for part in re.split(r"[,;\n]+", raw):
        pair = re.fullmatch(r"\s*(\d+)\s*:\s*(\d+|[ivxlcdmIVXLCDM]+|-)\s*", part)
        if not pair:
            raise ValueError("Use physical page:printed number; for example 2:48; 10:1; 12:iv; 20:- to resume automatic numbering.")
        physical=int(pair[1]); value=pair[2]
        editorial=None if value=="-" else int(value) if value.isdecimal() else value.lower()
        if isinstance(editorial,str) and roman_value(editorial) is None:raise ValueError("Invalid Roman folio.")
        if physical < 1 or (isinstance(editorial,int) and editorial < 1) or physical in rules:
            raise ValueError("Use positive numbers (or - to resume automatic numbering) and one rule per physical page.")
        rules[physical] = editorial
    return dict(sorted(rules.items()))


def get_lines(page):
    import pymupdf
    data = page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)
    result = []
    for block in data.get("blocks", []):
        for line in block.get("lines", []):
            text = "".join(span["text"] for span in line["spans"]).strip()
            if text:
                result.append((tuple(line["bbox"]), text))
    return result


def detect_columns(lines, rect):
    """Heuristic: many independent left/right lines occupying the same vertical span."""
    midpoint = (rect.x0 + rect.x1) / 2
    # Exclude edge furniture, short labels, and lines spanning the central gutter.
    low, high = rect.y0 + rect.height * .045, rect.y1 - rect.height * .045
    left, right = [], []
    tolerance = rect.width * .012
    for (x0, y0, x1, y1), text in lines:
        if y0 < low or y1 > high or len(text.split()) < 3:
            continue
        if x1 <= midpoint + tolerance and x0 < midpoint - rect.width * .10:
            left.append((y0,y1))
        elif x0 >= midpoint - tolerance and x1 > midpoint + rect.width * .10:
            right.append((y0,y1))
    if min(len(left),len(right)) < 5:
        return False
    # Five lines paired vertically, plus broad overlap of both columns.
    overlap = min(max(y[1] for y in left),max(y[1] for y in right)) - max(min(y[0] for y in left),min(y[0] for y in right))
    return overlap >= rect.height * .20 and min(len(left),len(right)) >= max(len(left),len(right)) * .25


def inspect_pdf(path, keep_analysis=False):
    import pymupdf
    with pymupdf.open(path) as doc:
        if doc.needs_pass:
            raise ValueError("Password-protected PDF.")
        from layout_tools import analyze_layout,edge_plan,safe_gutter
        from structure_tools import analyze,ordered_groups
        geometry,heads,feet,printed=analyze_layout(doc)
        structural=[]
        plans=[]
        columns, missing, texts, labels, ordered = [], [], [], [], []
        for index, page in enumerate(doc):
            labels.append(page.get_label() or "")
            lines = get_lines(page)
            top,bottom=edge_plan(geometry[index],heads[index],feet[index],printed[index])
            plan=analyze(page,geometry[index],safe_gutter(geometry[index],top|bottom))
            if keep_analysis:plans.append(plan if plan.reason or plan.removed else None)
            if plan.reason:
                structural.append({"physical":index+1,"reason":plan.reason,"overlapping_lines_removed":plan.removed,"alternate_readings":plan.ambiguous,"visual_gutter_confirmed":plan.visual,"toc_artifacts_removed":list(plan.toc_artifacts)})
                lines=[(l.box,l.text) for l in plan.lines]
            # Retain text for a rough alignment check, not OCR verification.
            texts.append("\n".join(text for _,text in lines))
            ordered.append("\n".join(l.text for group in ordered_groups(plan.lines,plan.gutter,page) for l in group) if plan.reason else ordered_text(page)[0])
            if len(texts[-1].strip()) < 30:
                missing.append(index+1)
            if plan.gutter is not None or detect_columns(lines,page.rect):
                columns.append(index+1)
        return PDFInfo(len(doc),labels,columns,missing,texts,printed,dict(doc.metadata or {}),ordered,structural,
                       ((geometry,heads,feet,list(printed)),plans) if keep_analysis else None)


def editorial_at(physical, rules):
    eligible = [k for k in rules if k<=physical]
    if not eligible:
        return None
    start = max(eligible)
    value=rules[start]
    if value is None:return None
    if isinstance(value,str):return to_roman(roman_value(value)+physical-start)
    return value + physical - start


def page_labels(text, rules=None, is_pdf=True, info=None, include_labels=True, check_text=True, numbering="Ambas", trusted_physical=False):
    """Never infer printed page from PDF metadata. Return output, count, warnings."""
    rules = rules or {}
    matches = list(MARKERS.finditer(text))
    ids = [int(m.group(1)) for m in matches]
    warnings = []
    valid_order = ids == list(range(len(ids)))
    if not ids:
        return text, 0, ["No recognized page marker; Markdown kept unchanged."]
    if not valid_order:
        warnings.append("Page markers out of sequence 0..N-1 or duplicated; numbering not rewritten.")
        return text,len(ids),warnings
    if info and len(ids) != info.count:
        warnings.append(f"Mismatch: PDF has {info.count} pages; Markdown has {len(ids)} markers. Original markers retained without printed numbering.")
        return text,len(ids),warnings
    if text[:matches[0].start()].strip():
        warnings.append("There is content before the first marker; verify page correspondence.")
    def repl(m):
        physical=int(m.group(1))+1
        manual=editorial_at(physical,rules)
        detected,origin=(info.printed[physical-1] if info and len(info.printed)>=physical else (None,"ausente"))
        if manual is not None:
            printed,origin=str(manual),"manual"
        else:
            printed=detected
        if not is_pdf:
            return f"[Página da conversão: {physical}]"
        if numbering=="Editorial":
            if printed:
                shown=" (inferida e corroborada por OCR)" if origin=="ocr_sequencia" else " (inferida)" if origin in ("ponta","deduzido") else " (não confirmada)" if origin=="isolado" else ""
                return f"[p. {printed}{shown}]"
            return f"[PDF {physical}, sem número editorial]"
        label=f"[Página do PDF: {physical}"
        if numbering=="Ambas" and printed:
            provenance={"lido":"lida na camada textual","manual":"manual","deduzido":"inferida","ponta":"inferida na extremidade","isolado":"não confirmada","ocr":"lida por OCR","ocr_sequencia":"inferida e corroborada por OCR"}.get(origin,origin)
            label+=f" | Página editorial ({provenance}): {printed}"
        elif numbering=="Ambas":
            label+=" | Página editorial: não identificada"
        if include_labels and info and info.labels[physical-1]:
            safe=info.labels[physical-1].replace("\n"," ").replace("]","").replace("|","/")
            label+=f" | Rótulo PDF (metadado): {safe}"
        return label+"]"
    if info and check_text:
        # Counter overlap is order-independent; low coverage is a warning, not a score.
        suspicious=[]
        order_warnings=[]
        for i,m in enumerate(matches):
            end=matches[i+1].start() if i+1<len(matches) else len(text)
            expected=words(info.texts[i])
            if len(expected)<30:
                continue
            got=words(text[m.end():end])
            coverage=sum((Counter(expected)&Counter(got)).values())/len(expected)
            if coverage<.75:
                suspicious.append(i+1)
            if i+1 in info.columns and len(info.ordered)>i:
                reference=words(info.ordered[i])
                # Heuristic: low sequential similarity relative to word coverage suggests column interleaving.
                if len(reference)>50 and SequenceMatcher(None,reference,got,autojunk=False).ratio()<.75 and coverage>.85:
                    order_warnings.append(i+1)
        if suspicious:
            warnings.append("Low correspondence with the PDF text layer on page(s): "+page_list(suspicious)+". Verify text and alignment.")
            if not trusted_physical:
                warnings.append("Original markers retained: source page mapping not independently established.")
                return text,len(ids),warnings
            warnings.append("Physical mapping is independently established by page-local conversion; page numbers retained despite lexical mismatch.")
        if order_warnings:
            warnings.append("Possible mixed reading order on page(s): "+page_list(order_warnings)+". Check columns and tables.")
    if info and numbering!="Física":
        uncertain=[i+1 for i,(value,origin) in enumerate(info.printed) if origin in ("ponta","deduzido","isolado") and editorial_at(i+1,rules) is None]
        if uncertain:warnings.append("Printed page numbering inferred or unconfirmed on page(s): "+page_list(uncertain)+".")
    return MARKERS.sub(repl,text),len(ids),warnings


def words(text):
    return re.findall(r"[^\W_]+",re.sub(r"(?<=\w)-\s*\n\s*(?=\w)","",re.sub(r"</?(?:strong|b|em|i|u|sup|sub)\b[^>]*>","",text,flags=re.I).replace("_","")).casefold())


def page_list(pages):
    preview=", ".join(map(str,pages[:20]))
    return preview + (f" … (+{len(pages)-20})" if len(pages)>20 else "")


def ordered_text(page):
    """Text-layer extraction; simple two-column reading order with spanning lines."""
    lines=get_lines(page)
    if not lines:
        return "",False
    is_two=detect_columns(lines,page.rect)
    if not is_two:
        return "\n".join(text for _,text in sorted(lines,key=lambda item:(round(item[0][1],1),item[0][0]))),False
    midpoint=(page.rect.x0+page.rect.x1)/2
    tol=page.rect.width*.012
    left,right,spans=[],[],[]
    for box,txt in lines:
        x0,y0,x1,y1=box
        # classify centered/spanning content as a boundary rather than a column
        center=(x0+x1)/2
        edge=y0<page.rect.y0+page.rect.height*.035 or y1>page.rect.y1-page.rect.height*.025
        if edge and abs(center-midpoint)<page.rect.width*.15:
            spans.append((box,txt))
        elif x1<=midpoint+tol and center<midpoint:
            left.append((box,txt))
        elif x0>=midpoint-tol and center>=midpoint:
            right.append((box,txt))
        else:
            spans.append((box,txt))
    key=lambda item:(round(item[0][1],1),item[0][0])
    spans.sort(key=key)
    result=[]
    for box,text in spans:
        y=box[1]
        for column in (left,right):
            before=[item for item in column if item[0][1]<y-1]
            result.extend(t for _,t in sorted(before,key=key))
            column[:]=[item for item in column if item[0][1]>=y-1]
        result.append(text)
    for column in (left,right):
        result.extend(t for _,t in sorted(column,key=key))
    return "\n".join(result),True

def strip_style(text, keep_bold=True, keep_italic=True):
    """Conservative Markdown emphasis cleanup; leave code fences/inline code intact."""
    if keep_bold and keep_italic:return text
    lines=[]; fenced=None
    for line in text.splitlines(keepends=True):
        fence=re.match(r"^\s{0,3}(`{3,}|~{3,})",line)
        if fence:
            char=fence[1][0]
            fenced=None if fenced==char else char if fenced is None else fenced
            lines.append(line);continue
        if fenced or line.startswith(("    ","\t")):
            lines.append(line);continue
        pieces=re.split(r"(`+[^`\n]*`+)",line)
        for i in range(0,len(pieces),2):
            part=pieces[i]
            # triple emphasis (bold+italics)
            part=re.sub(r"(?<![\\*])\*\*\*([^*\n]+)\*\*\*(?!\*)",
                        lambda m:("***" if keep_bold and keep_italic else "**" if keep_bold else "*" if keep_italic else "")+m[1]+("***" if keep_bold and keep_italic else "**" if keep_bold else "*" if keep_italic else ""),part)
            if not keep_bold:
                part=re.sub(r"(?<![\\*])\*\*([^*\n]+)\*\*(?!\*)",r"\1",part)
                part=re.sub(r"(?<![\\\w_])__([^_\n]+)__(?![\w_])",r"\1",part)
            if not keep_italic:
                part=re.sub(r"(?<![\\*])\*([^*\n]+)\*(?!\*)",r"\1",part)
                part=re.sub(r"(?<![\\\w_])_([^_\n]+)_(?![\w_])",r"\1",part)
            pieces[i]=part
        lines.append("".join(pieces))
    return "".join(lines)


def yaml_frontmatter(source,engine,info,options,rules):
    """JSON-quoted scalar values are valid YAML; no extra dependency or invented author."""
    values={"title":(info.metadata.get("title") or source.stem) if info else source.stem,
            "source":source.name,"converter":engine,
            "converted":datetime.date.today().isoformat(),
            "numbering":options.get("numbering","Ambas"),
            "app_name":"Foliomark","app_version":"5.9","performance_profile":options.get("performance_profile","Custom"),"validation_requested":bool(options.get("quality",True) and info),"conservative_repairs_requested":bool(options.get("quality",True) and options.get("autofix",True) and info)}
    if info:
        values["lexical_ocr_requested"]=bool(options.get("lexical_ocr",True) and options.get("ocr_assist",False))
        values["selective_ocr_requested"]=bool(options.get("ocr_assist",False) and engine=="PyMuPDF4LLM")
        if engine=="PyMuPDF4LLM":
            values["pdf_layout_requested"]=options.get("pdf_layout_mode","full")
            if options.get("pdf_layout_report") is not None:
                values["pdf_layout_report"]=options["pdf_layout_report"]
        if options.get("ocr_report") is not None:values["selective_ocr"]=options["ocr_report"]
        values["pdf_pages"]=info.count
        if info.structural:values["structural_diagnosis"]=info.structural
        if options.get("folio_ocr_report") is not None:values["folio_ocr"]=options["folio_ocr_report"]
        for key in ("author","subject","keywords","creationDate","modDate"):
            value=info.metadata.get(key)
            if value:values[key]=str(value)
        values["editorial_rules"]=rules
        values["printed_folios"]=[{"physical":i+1,"editorial":str(editorial_at(i+1,rules)) if editorial_at(i+1,rules) is not None else value,"origin":"manual" if editorial_at(i+1,rules) is not None else origin} for i,(value,origin) in enumerate(info.printed)]
    return "---\n"+"\n".join(f"{key}: {json.dumps(value,ensure_ascii=False)}" for key,value in values.items())+"\n---\n\n"


def normalize_display_markers(text):
    """Recognize desktop, supplied script and Sidekick marker forms for existing MD validation."""
    pattern=re.compile(r"^\[(?:Página do PDF: (\d+)(?: \| [^\n]*)?|PDF (\d+), sem número(?: editorial)?|p\. [^\]\n]+)\][ \t]*$|^<!-- page (\d+) -->[ \t]*$",re.M)
    # Do not count YAML metadata as content before the first marker.
    text=re.sub(r"\A---\s*\n.*?\n---\s*\n","",text,flags=re.S)
    ordinal=0
    inferred=False
    def repl(m):
        nonlocal ordinal,inferred
        ordinal+=1
        given=next((v for v in m.groups() if v),None)
        if given is None:inferred=True
        n=int(given) if given else ordinal
        return "{"+str(n-1)+"}"+"-"*48
    return pattern.sub(repl,text),inferred
