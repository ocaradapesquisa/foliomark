"""Read WordprocessingML directly. No renderer, Office, OCR or network.

Saved layout boundaries are evidence of a previous rendering, not verified pages.
Manual/section breaks and cached document statistics never supply page numbers.
"""
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree as ET
import datetime
import html
import json
import posixpath
import re
import zipfile

MAX_ENTRY = 64 * 1024 * 1024
MAX_TOTAL = 256 * 1024 * 1024
MAX_ENTRIES = 20000
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tif", ".tiff"}
W = {"http://schemas.openxmlformats.org/wordprocessingml/2006/main",
     "http://purl.oclc.org/ooxml/wordprocessingml/main"}

@dataclass
class Result:
    path: Path
    sections: int
    pages: int  # emitted saved boundary count, NOT verified page count
    warnings: list

def local(tag):
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""

def named(node, name):
    return node is not None and local(node.tag) == name

def child(node, name):
    return next((x for x in node if named(x, name)), None) if node is not None else None

def attr(node, key, default=""):
    if node is None:
        return default
    return next((v for k, v in node.attrib.items() if local(k) == key), default)

def integer(value, default=0, low=0, high=100000):
    try:
        n = int(value)
        return n if low <= n <= high else default
    except (ValueError, TypeError):
        return default

def on(node):
    return node is not None and attr(node, "val", "true").lower() not in ("false", "0", "off", "none")

def esc(s, html_mode=False):
    s = html.escape(s, quote=False)
    return s if html_mode else re.sub(r"([\\`*_\[\]#|])", r"\\\1", s)

def safe_id(s):
    # ids from the package, not displayed folios
    return re.sub(r"[^a-zA-Z0-9_-]", "_", s)[:100]

def rel_path(part):
    return posixpath.join(posixpath.dirname(part), "_rels", posixpath.basename(part)+".rels") if part else "_rels/.rels"

def resolve(part, target):
    try:
        u = urlsplit(target)
    except ValueError:
        return None
    if u.scheme or u.netloc or u.query or u.fragment:
        return None
    raw = unquote(u.path)
    if not raw or "\\" in raw or "\x00" in raw:
        return None
    p = posixpath.normpath(raw.lstrip("/") if raw.startswith("/") else posixpath.join(posixpath.dirname(part), raw))
    if p in (".", "..") or p.startswith("../"):
        return None
    return p

def active(node):
    """One markup-compatibility branch; omit deleted and moved-from text."""
    tag = local(node.tag)
    if tag in ("del", "moveFrom"):
        return
    if tag == "AlternateContent":
        choice = child(node, "Fallback")
        if choice is None:
            choice = child(node, "Choice")
        if choice is not None:
            yield from active(choice)
        return
    yield node
    # Text boxes/attachments have separate reading order, not main story pages.
    if tag in ("drawing", "pict", "object", "txbxContent", "pPr", "rPr", "sectPr"):
        return
    for x in node:
        yield from active(x)

class Document:
    def __init__(self, archive, stage, options, emit, stop):
        self.z = archive
        self.stage = stage
        self.o = options
        self.emit = emit
        self.stop = stop
        infos = archive.infolist()
        self.members = {i.filename: i for i in infos}
        if len(infos) != len(self.members) or len(infos) > MAX_ENTRIES:
            raise ValueError("DOCX has duplicate or excessive ZIP entries.")
        self.total = 0
        self.cache = {}
        self.rels_cache = {}
        self.warnings = []
        self.styles = {}
        self.num = {}
        self.abstract = {}
        self.counters = {}
        self.note_parts = {}
        self.note_ids = defaultdict(list)
        self.images = {}
        self.section = 0
        self.paragraph = 0
        self.table_index = 0
        self.saved = 0
        self.manual = 0
        self.has_saved = False
        self.fields = []
        self.part = ""
        self.section_records = []
        self.note_mode = False
        self.bookmarks = {}

    def check(self):
        if self.stop is not None and self.stop.is_set():
            raise RuntimeError("Cancelled")

    def warn(self, msg):
        if msg not in self.warnings:
            self.warnings.append(msg)

    def read(self, part):
        self.check()
        info = self.members.get(part)
        if info is None:
            raise ValueError("Missing DOCX resource: " + part)
        if info.flag_bits & 1:
            raise ValueError("Encrypted DOCX resource is not supported.")
        if info.file_size > MAX_ENTRY or self.total + info.file_size > MAX_TOTAL:
            raise ValueError("DOCX exceeds safe extraction size limits.")
        self.total += info.file_size
        return self.z.read(info)

    def parse(self, part):
        if part not in self.cache:
            data = self.read(part)
            # Include UTF-16/32 encodings in the declaration check.
            if re.search(br"<!\s*(?:DOCTYPE|ENTITY)\b", data.replace(b"\x00", b""), re.I):
                raise ValueError("Unsupported DTD/entity declaration in DOCX XML.")
            try:
                self.cache[part] = ET.fromstring(data)
            except ET.ParseError as exc:
                raise ValueError(f"Invalid DOCX XML ({part}): {exc}") from exc
        return self.cache[part]

    def relationships(self, part):
        if part not in self.rels_cache:
            rp = rel_path(part)
            items = {}
            if rp in self.members:
                for n in self.parse(rp):
                    if named(n, "Relationship"):
                        ident = attr(n, "Id")
                        if ident in items:
                            raise ValueError("Duplicate DOCX relationship identifier.")
                        external = attr(n, "TargetMode").lower() == "external"
                        t = attr(n, "Target")
                        items[ident] = (attr(n, "Type").rsplit("/", 1)[-1], t if external else resolve(part, t), external)
            self.rels_cache[part] = items
        return self.rels_cache[part]

    def related(self, part, kind, fallback=None):
        for t, dest, external in self.relationships(part).values():
            if t == kind and not external and dest in self.members:
                return dest
        return fallback if fallback in self.members else None

    def load(self):
        self.main = self.related("", "officeDocument", "word/document.xml")
        if not self.main:
            raise ValueError("Not a readable DOCX: main WordprocessingML part missing.")
        root = self.parse(self.main)
        if local(root.tag) != "document" or root.tag.split("}")[0].lstrip("{") not in W:
            raise ValueError("Not a supported WordprocessingML document.")
        self.body = child(root, "body")
        if self.body is None:
            raise ValueError("DOCX main body is missing.")
        self.part = self.main
        for kind, name in (("styles", "styles.xml"), ("numbering", "numbering.xml")):
            part = self.related(self.main, kind, posixpath.join(posixpath.dirname(self.main), name))
            if part is None:
                continue
            root = self.parse(part)
            if kind == "styles":
                self.styles = {attr(x, "styleId"): x for x in root if named(x, "style")}
                self.default_style = next((i for i, x in self.styles.items() if attr(x,"type")=="paragraph" and attr(x,"default") in ("1","true")), "")
                dd = child(root, "docDefaults")
                self.defaults = child(child(dd, "rPrDefault"), "rPr")
            else:
                self.abstract = {attr(x, "abstractNumId"): x for x in root if named(x, "abstractNum")}
                self.num = {attr(x, "numId"): x for x in root if named(x, "num")}
        for kind in ("footnotes", "endnotes"):
            part = self.related(self.main, kind, posixpath.join(posixpath.dirname(self.main), kind+".xml"))
            if part:
                self.note_parts[kind] = part
        self.source_saved = sum(named(n, "lastRenderedPageBreak") for n in active(self.body))
        self.has_saved = self.source_saved > 0
        if not any(named(n,"t") and (n.text or "").strip() for n in active(self.body)):
            self.warn("No editable main-story text found. Native DOCX does not OCR images; export an authoritative PDF for OCR if needed.")
        if any(local(n.tag) in ("commentRangeStart","commentReference") for n in self.body.iter()):
            self.warn("Word review comments are not converted; footnotes and endnotes are retained separately.")
        if any(local(n.tag) in ("ins", "del", "moveFrom", "moveTo") for n in self.body.iter()):
            self.warn("Tracked changes detected: current text (insertions/move-to) retained; deleted/move-from text omitted.")
        for n in active(self.body):
            if named(n, "bookmarkStart") and attr(n, "name") and not attr(n, "name").startswith("_"):
                name=attr(n, "name")
                self.bookmarks[name]="docx-bookmark-"+safe_id(attr(n,"id",name))
        self.meta = {}
        core = self.related("", "core-properties", "docProps/core.xml")
        if core:
            keys = {"title":"title", "creator":"author", "subject":"subject", "description":"description",
                    "keywords":"keywords", "language":"language", "created":"created", "modified":"modified",
                    "lastModifiedBy":"last_modified_by"}
            for n in self.parse(core):
                if local(n.tag) in keys and n.text:
                    self.meta[keys[local(n.tag)]] = n.text
        app = self.related("", "extended-properties", "docProps/app.xml")
        if app:
            root = self.parse(app)
            n=child(root,"Pages")
            if n is not None and n.text and n.text.isdigit():
                self.meta["docx_cached_page_count_unverified"]=int(n.text)
            v=child(root,"Application")
            if v is not None and v.text:self.meta["source_application"]=v.text

    def chain(self, style_id):
        result = []
        seen = set()
        while style_id and style_id in self.styles and style_id not in seen:
            seen.add(style_id)
            x = self.styles[style_id]
            result.append(x)
            style_id = attr(child(x, "basedOn"), "val")
        return list(reversed(result))

    def paragraph_props(self, p):
        direct = child(p, "pPr")
        style = attr(child(direct, "pStyle"), "val", getattr(self,"default_style",""))
        chain = self.chain(style)
        return chain, [child(s,"pPr") for s in chain]+[direct]

    def prop(self, layers, tag):
        return next((n for x in reversed(layers) if (n:=child(x,tag)) is not None),None)

    def run_styles(self, run, p_styles, html_mode):
        direct=child(run,"rPr")
        char=attr(child(direct,"rStyle"),"val")
        layers=[getattr(self,"defaults",None)]+[child(s,"rPr") for s in p_styles]+[child(s,"rPr") for s in self.chain(char)]+[direct]
        tags=[]
        if self.o.get("bold",True) and on(self.prop(layers,"b")):tags.append(("<strong>","</strong>"))
        if self.o.get("italic",True) and on(self.prop(layers,"i")):tags.append(("<em>","</em>"))
        if self.o.get("underline",True) and on(self.prop(layers,"u")):tags.append(("<u>","</u>"))
        if on(self.prop(layers,"strike")):tags.append(("<s>","</s>"))
        if self.o.get("scripts",True):
            v=attr(self.prop(layers,"vertAlign"),"val")
            if v=="superscript":tags.append(("<sup>","</sup>"))
            elif v=="subscript":tags.append(("<sub>","</sub>"))
        return tags

    def decorate(self, text, tags, html_mode):
        if not text or not text.strip():
            return esc(text,html_mode)
        leading=text[:len(text)-len(text.lstrip())]
        trailing=text[len(text.rstrip()):]
        core=esc(text.strip(),html_mode)
        for start,end in reversed(tags):
            core=start+core+end
        return esc(leading,html_mode)+core+esc(trailing,html_mode)

    def locator(self, label, html_mode):
        # Plain labels inside HTML tables; never split a native table into
        # invalid Markdown merely because a saved boundary is in a cell.
        return "<br><span>"+html.escape(label)+"</span><br>" if html_mode else "\n\n"+label+"\n\n"

    def boundary(self, kind, html_mode):
        if self.part != self.main or self.note_mode:
            return ""
        if kind == "saved":
            self.saved += 1
            return self.locator(f"[DOCX saved page segment: {self.saved+1} | Boundary: last saved layout; not verified]",html_mode)
        self.manual += 1
        return self.locator("[DOCX explicit page break | No page number assigned]",html_mode)

    def image(self, node, html_mode):
        if self.o.get("no_images",True):
            return ""
        ident=""
        desc=""
        for x in node.iter():
            if local(x.tag) in ("blip","imagedata"):
                ident=attr(x,"embed") or attr(x,"id") or attr(x,"link")
            if local(x.tag) in ("docPr","cNvPr"):
                desc=attr(x,"descr") or attr(x,"title") or desc
        rel=self.relationships(self.part).get(ident)
        if not rel or rel[2] or rel[0]!="image" or not rel[1]:
            self.warn("An image is linked externally or has no supported embedded resource; not fetched.")
            return esc("[Image unavailable]",html_mode)
        path=rel[1]; ext=Path(path).suffix.lower()
        if ext not in IMAGE_EXT:
            self.warn("An embedded vector/unsupported image format was not extracted: "+ext)
            return esc("[Unsupported embedded image]",html_mode)
        if path not in self.images:
            name=f"images/image-{len(self.images)+1:04d}{ext}"
            f=self.stage/name;f.parent.mkdir(exist_ok=True)
            f.write_bytes(self.read(path));self.images[path]=name
        name=self.images[path]
        desc=desc or "Embedded image"
        return f'<img src="{name}" alt="{html.escape(desc,quote=True)}">' if html_mode else f"![{esc(desc)}]({name})"

    def note_ref(self, node, html_mode):
        kind="footnotes" if named(node,"footnoteReference") else "endnotes"
        ident=attr(node,"id")
        if ident not in self.note_ids[kind]:self.note_ids[kind].append(ident)
        label=("Footnote" if kind=="footnotes" else "Endnote")+" ID "+ident
        noteid="docx-"+kind+"-"+safe_id(ident)
        return f'<sup><a href="#{noteid}">{html.escape(label)}</a></sup>'

    def run(self, node, p_styles, html_mode):
        tags=self.run_styles(node,p_styles,html_mode)
        out=[];buf=[]
        def flush():
            if buf:
                # Adjacent text within one run uses one style wrapper.
                out.append(self.decorate("".join(buf),tags,html_mode));buf.clear()
        for x in node:
            self.check()
            tag=local(x.tag)
            if tag=="t":
                if not self.fields or all(self.fields):buf.append(x.text or "")
            elif tag in ("instrText","delText","rPr"):
                continue
            elif tag=="fldChar":
                flush();v=attr(x,"fldCharType")
                if v=="begin":self.fields.append(False)
                elif v=="separate" and self.fields:self.fields[-1]=True
                elif v=="end" and self.fields:self.fields.pop()
            elif tag=="lastRenderedPageBreak":
                flush();out.append(self.boundary("saved",html_mode))
            elif self.fields and not all(self.fields):
                continue
            elif tag=="tab":buf.append("\t" if not html_mode else "    ")
            elif tag in ("br","cr"):
                flush()
                if attr(x,"type")=="page":out.append(self.boundary("manual",html_mode))
                else:out.append("<br>" if html_mode else "  \n")
            elif tag in ("footnoteReference","endnoteReference"):
                flush();out.append(self.note_ref(x,html_mode))
            elif tag in ("footnoteRef","endnoteRef"):
                continue  # actual reference label is generated by Word; source ID is retained separately
            elif tag in ("noBreakHyphen","softHyphen"):
                buf.append("\u2011" if tag=="noBreakHyphen" else "\u00ad")
            elif tag in ("drawing","pict","object"):
                flush()
                if any(named(n,"txbxContent") for n in x.iter()):
                    self.warn("Text box/shape reading order is not guaranteed; embedded text is retained inline.")
                    for box in x.iter():
                        if named(box,"txbxContent"):
                            out.append(esc("[Text box: "+" ".join(t.text or "" for t in box.iter() if named(t,"t"))+"]",html_mode))
                if tag=="object":self.warn("Embedded OLE object is not converted.")
                else:out.append(self.image(x,html_mode))
            elif tag=="sym":
                flush();self.warn("An encoded symbol uses a source font; exact glyph may need review.")
                code=attr(x,"char")
                try:out.append(esc(chr(int(code,16)),html_mode))
                except (ValueError,OverflowError):out.append(esc("[Unresolved symbol]",html_mode))
            elif tag in ("oMath","oMathPara"):
                flush();self.warn("Math text retained without full equation layout.")
                out.append(esc("".join(t.text or "" for t in x.iter() if named(t,"t")),html_mode))
        flush()
        return "".join(out)

    def inline(self, node, p_styles, html_mode):
        tag=local(node.tag)
        if tag in ("pPr","rPr","del","moveFrom","bookmarkEnd","proofErr","commentRangeStart","commentRangeEnd"):
            return ""
        if tag=="r":return self.run(node,p_styles,html_mode)
        if tag=="bookmarkStart":
            dest=self.bookmarks.get(attr(node,"name"))
            return f'<a id="{dest}"></a>' if dest else ""
        if tag=="hyperlink":
            # HTML anchor around a labelled page boundary can hide its source
            # locator; leave such link text intact and flag the partial link.
            value="".join(self.inline(x,p_styles,html_mode) for x in node)
            rel=self.relationships(self.part).get(attr(node,"id"))
            anchor=self.bookmarks.get(attr(node,"anchor"))
            url="#"+anchor if anchor else None
            if rel and rel[2]:
                try:
                    u=urlsplit(rel[1])
                    if u.scheme.lower() in ("http","https","mailto"):url=rel[1]
                except ValueError:pass
            if url and "[DOCX " in value:
                self.warn("A hyperlink crosses a saved/explicit page break; link text and boundary retained without wrapping the boundary in a link.")
            if url and "[DOCX " not in value and not re.search(r"[\r\n]",value):
                if html_mode:return f'<a href="{html.escape(url,quote=True)}">{value}</a>'
                if not re.search(r"[\s()<>]",url):return f"[{value}]({url})"
            return value
        if tag=="AlternateContent":
            x=child(node,"Fallback")
            if x is None:x=child(node,"Choice")
            return self.inline(x,p_styles,html_mode) if x is not None else ""
        if tag=="sdt":
            x=child(node,"sdtContent")
            return self.inline(x,p_styles,html_mode) if x is not None else ""
        if tag in ("oMath","oMathPara"):
            self.warn("Math text retained without full equation layout.")
            return esc("".join(t.text or "" for t in node.iter() if named(t,"t")),html_mode)
        if tag in ("drawing","pict"):return self.image(node,html_mode)
        if tag=="fldSimple":
            # Cached result only, no field execution.
            return "".join(self.inline(x,p_styles,html_mode) for x in node)
        return "".join(self.inline(x,p_styles,html_mode) for x in node)

    def heading(self, chain, layers):
        n=self.prop(layers,"outlineLvl")
        v=integer(attr(n,"val"),99,0,8)
        if v<=8:return min(v+1,6)
        for st in reversed(chain):
            name=attr(child(st,"name"),"val") or attr(st,"styleId")
            m=re.fullmatch(r"(?i)heading\s*([1-9])",name)
            if m:return min(int(m[1]),6)
            if name.lower()=="title":return 1
        return 0

    def list_prefix(self, layers):
        # Use explicit numbering definitions; do not infer ordinary text as a list.
        prop=self.prop(layers,"numPr")
        numid=attr(child(prop,"numId"),"val")
        if not numid or numid=="0":return ""
        level=integer(attr(child(prop,"ilvl"),"val"),0,0,8)
        num=self.num.get(numid)
        abstract=self.abstract.get(attr(child(num,"abstractNumId"),"val"))
        lv=next((x for x in abstract if named(x,"lvl") and attr(x,"ilvl")==str(level)),None) if abstract is not None else None
        override=next((x for x in num if named(x,"lvlOverride") and attr(x,"ilvl")==str(level)),None) if num is not None else None
        if child(override,"lvl") is not None:lv=child(override,"lvl")
        if lv is None:
            self.warn("A list numbering definition is missing; list marker retained without invented number.")
            return "- "
        fmt=attr(child(lv,"numFmt"),"val")
        if fmt=="none":return ""
        if fmt=="bullet":return "- "
        # Cache counters per list/level; common decimal lists are reconstructed.
        # Multilevel/custom numbering formats require visual review.
        start=integer(attr(child(override,"startOverride"),"val",attr(child(lv,"start"),"val","1")),1,0)
        key=(numid,level)
        self.counters[key]=self.counters.get(key,start-1)+1
        for k in list(self.counters):
            if k[0]==numid and k[1]>level:del self.counters[k]
        pattern=attr(child(lv,"lvlText"),"val")
        if fmt=="decimal" and (not pattern or pattern==f"%{level+1}."):
            return str(self.counters[key])+". "
        if fmt=="decimal" and pattern and re.fullmatch(r"%[1-9](?:\.%[1-9])*[.)]?",pattern):
            labels=[]
            for m in re.finditer(r"%([1-9])",pattern):
                n=int(m[1])-1
                if (numid,n) not in self.counters:break
                labels.append((m[0],str(self.counters[numid,n])))
            else:
                for var,val in labels:pattern=pattern.replace(var,val)
                return pattern+" "
        self.warn("Custom list numbering may differ from Word; item order is retained.")
        return "- "

    def paragraph_text(self,p,html_mode=False,in_table=False):
        self.check()
        main=self.part==self.main and not self.note_mode
        if main:self.paragraph+=1
        chain,layers=self.paragraph_props(p)
        explicit=on(self.prop(layers,"pageBreakBefore"))
        # Manual break directive is evidence of a break, not a numbered page.
        loc=self.boundary("manual",html_mode) if explicit else ""
        body=loc+"".join(self.inline(x,chain,html_mode) for x in p)
        if not body.strip():return ""
        # Adjacent Word runs can arbitrarily split one lexical word. Merge
        # equivalent neighboring wrappers (including nested common styles).
        previous=None
        while previous!=body:
            previous=body
            body=re.sub(r"</(strong|em|u|s|sup|sub)><\1>","",body)
            for seq in (("strong","em","u"),("strong","em"),("strong","u"),("em","u")):
                close="".join("</"+x+">" for x in reversed(seq))
                op="".join("<"+x+">" for x in seq)
                body=body.replace(close+op,"")
        heading=self.heading(chain,layers) if self.o.get("headings",True) else 0
        prefix=self.list_prefix(layers) if self.o.get("lists",True) and not heading else ""
        if prefix:
            body=esc(prefix,html_mode)+body
        if html_mode:
            return f"<h{heading}>{body}</h{heading}>" if heading else "<p>"+body+"</p>"
        result=("#"*heading+" " if heading and not loc else "")+body.strip()
        if main and not self.has_saved and not in_table:
            result=f"[DOCX section: {self.section} | Paragraph: {self.paragraph}]\n\n"+result
        return result+"\n\n"

    def structural_children(self,node,tag):
        for x in node:
            k=local(x.tag)
            if k==tag:yield x
            elif k in ("ins","moveTo","customXml"):
                yield from self.structural_children(x,tag)
            elif k=="sdt":
                n=child(x,"sdtContent")
                if n is not None:yield from self.structural_children(n,tag)
            elif k=="AlternateContent":
                n=child(x,"Fallback")
                if n is None:n=child(x,"Choice")
                if n is not None:yield from self.structural_children(n,tag)

    def table(self,node,html_mode=False):
        """HTML preserves the actual rows/cells, including well-formed merges."""
        self.check()
        main=self.part==self.main and not self.note_mode
        if main:self.table_index+=1
        tableid=self.table_index
        rows=[]
        vertical={}
        for tr in self.structural_children(node,"tr"):
            self.check()
            row=[];new_vertical={}
            rp=child(tr,"trPr")
            header=on(child(rp,"tblHeader"))
            col=integer(attr(child(rp,"gridBefore"),"val"),0,0,10000)
            if col:row.append({"tag":"th" if header else "td","span":col,"rows":1,"body":""})
            for tc in self.structural_children(tr,"tc"):
                tp=child(tc,"tcPr")
                span=integer(attr(child(tp,"gridSpan"),"val"),1,1,10000)
                merge=child(tp,"vMerge")
                v=attr(merge,"val","continue") if merge is not None else ""
                # Capture boundaries even in a continuation cell, rather than
                # discarding them along with the empty continuation.
                content=self.blocks(tc,html_mode=True,in_table=True)
                owner=vertical.get((col,span))
                if v=="continue" and owner is not None and not content.strip():
                    owner["rows"]+=1;new_vertical[(col,span)]=owner
                else:
                    if v=="continue":
                        self.warn("A vertical table merge was ambiguous or nonempty; source cell retained separately.")
                    cell={"tag":"th" if header else "td","span":span,"rows":1,"body":content}
                    row.append(cell)
                    if v=="restart":new_vertical[(col,span)]=cell
                col+=span
            trailing=integer(attr(child(rp,"gridAfter"),"val"),0,0,10000)
            if trailing:row.append({"tag":"th" if header else "td","span":trailing,"rows":1,"body":""})
            rows.append(row);vertical=new_vertical
        pieces=["<table>"]
        for row in rows:
            pieces.append("<tr>")
            for c in row:
                a=(f' colspan="{c["span"]}"' if c["span"]>1 else "")+(f' rowspan="{c["rows"]}"' if c["rows"]>1 else "")
                pieces.append(f'<{c["tag"]}{a}>{c["body"]}</{c["tag"]}>')
            pieces.append("</tr>")
        pieces.append("</table>")
        label=f"[DOCX section: {self.section} | Table: {tableid}]" if main else ""
        if html_mode:
            return (f"<p>{label}</p>" if label else "")+"".join(pieces)
        return (label+"\n\n" if label else "")+"\n".join(pieces)+"\n\n"

    def blocks(self,node,html_mode=False,in_table=False):
        out=[]
        for x in node:
            self.check();tag=local(x.tag)
            if tag=="p":out.append(self.paragraph_text(x,html_mode,in_table))
            elif tag=="tbl":
                out.append(self.table(x,html_mode))
            elif tag in ("del","moveFrom","sectPr","tcPr","trPr","tblPr","tblGrid"):
                continue
            elif tag=="sdt":
                c=child(x,"sdtContent")
                if c is not None:out.append(self.blocks(c,html_mode,in_table))
            elif tag=="AlternateContent":
                c=child(x,"Fallback")
                if c is None:c=child(x,"Choice")
                if c is not None:out.append(self.blocks(c,html_mode,in_table))
            elif tag=="altChunk":
                self.warn("Alternate external/embedded document chunk not converted; review original.")
                out.append("<p>[Unconverted alternate content]</p>" if html_mode else "[Unconverted alternate content]\n\n")
            elif tag in ("ins","moveTo","customXml"):
                out.append(self.blocks(x,html_mode,in_table))
        return "".join(out)

    def body_groups(self):
        """Partition at section-ending properties; properties describe preceding section."""
        parts=[];xs=[]
        for n in self.body:
            if named(n,"sectPr"):
                parts.append((xs,n));xs=[]
                continue
            xs.append(n)
            if named(n,"p"):
                s=child(child(n,"pPr"),"sectPr")
                if s is not None:
                    parts.append((xs,s));xs=[]
        if xs or not parts:parts.append((xs,None))
        return parts

    def header_footer(self,sect,kind,inherited):
        # Header/footer parts are section resources, not repeated body text.
        # The section can inherit an earlier resource when no reference exists.
        refs=inherited.copy()
        if sect is not None:
            for n in sect:
                if named(n,kind+"Reference"):
                    refs[attr(n,"type","default")]=attr(n,"id")
        if not self.o.get(kind+"s",False):
            return "",refs
        out=[]
        prev=self.part;prev_fields=self.fields;prev_counters=self.counters;self.note_mode=True
        try:
            for variant,rid in refs.items():
                rel=self.relationships(self.main).get(rid)
                if not rel or rel[2] or rel[0]!=kind or rel[1] not in self.members:
                    self.warn(f"An unavailable {kind} resource was not extracted.");continue
                self.part=rel[1]
                self.fields=[];self.counters={}
                value=self.blocks(self.parse(self.part))
                if value.strip():out.append(f"[DOCX section {self.section} {kind}: {variant} | Source part; not repeated per page]\n\n"+value)
        finally:
            self.part=prev;self.note_mode=False;self.fields=prev_fields;self.counters=prev_counters
        return "".join(out),refs

    def notes(self):
        out=[]
        saved_fields=self.fields; saved_counters=self.counters
        self.note_mode=True
        for kind in ("footnotes","endnotes"):
            part=self.note_parts.get(kind)
            if not part:
                if self.note_ids[kind]:self.warn(f"Referenced {kind} resource is missing.")
                continue
            self.part=part
            entries={attr(n,"id"):n for n in self.parse(part) if local(n.tag)==kind[:-1] and attr(n,"type","normal")=="normal"}
            ids=list(self.note_ids[kind])+[i for i in entries if i not in self.note_ids[kind]]
            if not ids:continue
            out.append("\n\n## "+("Footnotes" if kind=="footnotes" else "Endnotes")+" (DOCX source IDs, not verified printed numbering)\n\n")
            for i in ids:
                self.check()
                n=entries.get(i)
                if n is None:
                    self.warn(f"Missing {kind} source ID {i}.");continue
                self.fields=[];self.counters={}
                value=self.blocks(n)
                out.append(f'<a id="docx-{kind}-{safe_id(i)}"></a>\n\n**Source ID {esc(i)}**\n\n'+value)
        self.note_mode=False;self.part=self.main;self.fields=saved_fields;self.counters=saved_counters
        return "".join(out)

    def convert(self):
        self.load()
        out=[]
        groups=self.body_groups()
        if self.has_saved:
            out.append("[DOCX saved page segment: 1 | Counted from last saved layout; not verified]\n\n")
        heads={};feet={}
        for i,(xs,sect) in enumerate(groups,1):
            self.check();self.section=i
            number=child(sect,"pgNumType")
            record={"section":i}
            for k in ("start","fmt","chapStyle","chapSep"):
                if attr(number,k):record[k]=attr(number,k)
            sect_type=attr(child(sect,"type"),"val")
            if sect_type:record["section_break_type"]=sect_type
            self.section_records.append(record)
            # Retain explicit format/start as declarations only, not page labels.
            label=f"[DOCX section: {i}]"
            if number is not None:
                fields=[f"{k}={esc(record[k])}" for k in ("start","fmt","chapStyle","chapSep") if k in record]
                if fields:label+="\n\n[Declared page numbering: "+", ".join(fields)+" | Not verified printed pages]"
            out.append(label+"\n\n")
            if self.o.get("headers",False) or self.o.get("footers",False):
                self.warn("Header/footer resources are section-level; dynamic field values and per-page variants are not verified.")
            h,heads=self.header_footer(sect,"header",heads);out.append(h)
            tmp=ET.Element("group")
            tmp.extend(xs)
            out.append(self.blocks(tmp))
            f,feet=self.header_footer(sect,"footer",feet);out.append(f)
            self.emit(f"DOCX section {i}/{len(groups)}: {self.paragraph} main-story paragraph(s), {self.saved} saved boundary/boundaries.")
        out.append(self.notes())
        if self.saved != self.source_saved:
            self.warn(f"Only {self.saved} of {self.source_saved} detected saved layout boundaries were emitted; check original source.")
        if self.has_saved and not self.saved:
            out=[x for x in out if not x.startswith("[DOCX saved page segment: 1 |")]
        if not self.saved:
            self.warn("DOCX has no usable saved layout boundaries. Section/paragraph/table locators are not printed pages.")
        else:
            self.warn("DOCX saved layout boundaries may be stale or incomplete. Segment ordinals count stored breaks; not verified physical or printed page numbers.")
        if self.manual:self.warn("Explicit page breaks retained separately; not counted as saved page boundaries.")
        if any("section_break_type" in x for x in self.section_records):
            self.warn("Section break declarations are preserved; continuous/odd/even pagination is not simulated.")
        if self.meta.get("docx_cached_page_count_unverified") and self.meta["docx_cached_page_count_unverified"] != self.saved+1:
            self.warn("Cached DOCX page statistic differs from saved boundary segment count; never used to synthesize page numbers.")
        return "".join(out).strip()+"\n"


def convert_docx(source,stage,options,emit=print,stop=None):
    source=Path(source);stage=Path(stage)
    try:
        with zipfile.ZipFile(source) as z:
            doc=Document(z,stage,options,emit,stop)
            body=doc.convert()
    except zipfile.BadZipFile as exc:
        raise ValueError("Invalid or encrypted DOCX package; open it in an authorized editor and save an unencrypted .docx.") from exc
    doc.check()
    meta=dict(doc.meta)
    meta.setdefault("title",source.stem)
    meta.update(source=source.name,converter="Native DOCX (Open XML)",app_name="Foliomark",app_version="5.8",
                converted=datetime.date.today().isoformat(),performance_profile="Native DOCX",
                docx_saved_boundary_count=doc.saved,docx_detected_boundary_count=doc.source_saved,docx_saved_segment_count=doc.saved+1 if doc.saved else None,
                docx_explicit_break_count=doc.manual,docx_section_count=doc.section,docx_sections=doc.section_records,
                docx_main_paragraph_count=doc.paragraph,docx_table_count=doc.table_index,
                pagination="last saved layout segments, unverified; no rendered or printed folios invented" if doc.saved else "no saved pagination; structural locators only",
                docx_warnings=doc.warnings)
    if options.get("yaml",True):
        body="---\n"+"\n".join(k+": "+json.dumps(v,ensure_ascii=False) for k,v in meta.items())+"\n---\n\n"+body
    path=stage/"document.md";path.write_text(body,encoding="utf-8")
    return Result(path,doc.section,doc.saved,doc.warnings)
