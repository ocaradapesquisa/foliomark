"""Offline EPUB 2/3 extraction. Preserve spine order and actual page landmarks;
never synthesize editorial page numbers. No rendering, OCR or extra libraries.
"""
from dataclasses import dataclass
from pathlib import Path
from collections import defaultdict
from urllib.parse import urlsplit, unquote, quote
from xml.etree import ElementTree as ET
import datetime
import hashlib
import html
import html.entities
import json
import posixpath
import re
import zipfile

EPUB_NS="http://www.idpf.org/2007/ops"
XHTML_TYPES={"application/xhtml+xml","text/html"}
IMAGE_EXT={".png",".jpg",".jpeg",".gif",".webp",".bmp",".tiff",".tif",".avif"}
MAX_ENTRY=32*1024*1024
MAX_TOTAL=256*1024*1024

@dataclass
class Result:
    path:Path
    sections:int
    pages:int
    warnings:list

@dataclass(frozen=True)
class Break:
    value:str

def local(s):return s.rsplit("}",1)[-1].lower() if isinstance(s,str) else ""
def attr(node,key,default=""):
    return next((v for k,v in node.attrib.items() if local(k)==key),default)
def types(node):return set(node.get("{"+EPUB_NS+"}type","").split())
def text(node):return " ".join("".join(node.itertext()).split())
def clean_label(s):return " ".join(s.split()).replace("[","(").replace("]",")").replace("|","/")[:300]
def normalize_page(s):
    # Accept only an explicit language label preceding a simple folio.
    m=re.fullmatch(r"(?i)(?:page|página|p\.)\s+([0-9]+[a-z]?|[ivxlcdm]+)",s)
    return m.group(1) if m else s
def anchor_id(path,frag=""):
    return "epub-"+hashlib.sha256((path+"#"+frag).encode()).hexdigest()[:20]
def esc(s,html_mode=False,pre=False):
    s=html.escape(s,quote=False)
    if not pre:s=re.sub(r"[\t\r\n\f ]+"," ",s)
    if not html_mode and not pre:s=re.sub(r"([\\`*_\[\]#|])",r"\\\1",s)
    return s

def target(base,href):
    """Resolve decoded local ZIP paths without network or filesystem access."""
    try:u=urlsplit(href)
    except ValueError:return None
    if u.scheme or u.netloc or u.query:return None
    raw=unquote(u.path)
    if "\\" in raw or raw.startswith("/") or "\x00" in raw:return None
    p=posixpath.normpath(posixpath.join(posixpath.dirname(base),raw)) if raw else base
    if p in (".","..") or p.startswith("../") or not p:return None
    return p,unquote(u.fragment)

def xml(data):
    # XML parsers need no external DTD for XHTML. Decode common HTML entities
    # to numeric references; reject custom entity declarations/internal DTDs.
    if re.search(br"<!ENTITY\s|<!DOCTYPE[^>]*\[",data,re.I):
        raise ValueError("EPUB XML contains unsupported custom entities / internal DTD.")
    def substitute(m):
        name=m[1].decode("ascii")
        if name in ("amp","lt","gt","apos","quot"):return m[0]
        value=html.entities.html5.get(name+";")
        return "".join("&#"+str(ord(c))+";" for c in value).encode() if value else m[0]
    return ET.fromstring(re.sub(br"&([A-Za-z][A-Za-z0-9]+);",substitute,data))

class Book:
    def __init__(self,z,stage,options,stop,emit):
        self.z=z;self.stage=stage;self.options=options;self.stop=stop;self.emit=emit
        self.members={i.filename:i for i in z.infolist()}
        if len(self.members)!=len(z.infolist()):raise ValueError("EPUB contains duplicate ZIP entries.")
        self.total=0;self.warnings=[];self.documents={};self.ids={};self.duplicates={}
        self.manifest={};self.by_path={};self.spine=[];self.supplementary=set();self.page_map=defaultdict(list)
        self.page_records=[];self.images={};self.emitted_pages=set();self.emitted_ids=set()
    def check(self):
        if self.stop is not None and self.stop.is_set():raise RuntimeError("Cancelled")
    def warn(self,msg):
        if msg not in self.warnings:self.warnings.append(msg)
    def read(self,path):
        self.check()
        if path not in self.members:raise ValueError("Missing EPUB resource: "+path)
        info=self.members[path]
        if info.flag_bits&1:raise ValueError("Encrypted EPUB resource; DRM/password removal is not supported.")
        if info.file_size>MAX_ENTRY or self.total+info.file_size>MAX_TOTAL:raise ValueError("EPUB resources exceed the safe extraction size limit.")
        self.total+=info.file_size
        return self.z.read(info)
    def parse(self,path):
        try:return xml(self.read(path))
        except ET.ParseError as exc:raise ValueError(f"Invalid EPUB XML in {path}: {exc}") from exc
    def load(self):
        container=self.parse("META-INF/container.xml")
        rootfile=next((attr(x,"full-path") for x in container.iter() if local(x.tag)=="rootfile" and attr(x,"full-path")),None)
        if not rootfile or rootfile not in self.members:raise ValueError("No valid EPUB package (OPF) in container.")
        self.opf=rootfile;package=self.parse(rootfile)
        metadata=next((x for x in package if local(x.tag)=="metadata"),None)
        self.meta={}; ids=[]
        if metadata is not None:
            for key,out in (("title","title"),("creator","author"),("language","language"),("publisher","publisher"),("date","publication_date"),("rights","rights"),("source","source_edition"),("subject","subject")):
                vals=list(dict.fromkeys(text(x) for x in metadata if local(x.tag)==key and text(x)))
                if vals:self.meta[out]=vals[0] if len(vals)==1 else vals
            for x in metadata:
                tag=local(x.tag);val=text(x)
                if tag=="identifier" and val:ids.append(val)
                if tag=="identifier" and val and (val.lower().startswith("urn:isbn:") or attr(x,"scheme").lower()=="isbn"):
                    self.meta.setdefault("isbn",[]).append(re.sub(r"(?i)^urn:isbn:","",val))
                if tag=="meta" and attr(x,"property") in ("schema:pageBreakSource","pageBreakSource","rendition:layout") and val:self.meta[attr(x,"property")]=val
        if ids:self.meta["identifiers"]=list(dict.fromkeys(ids))
        manifest=next((x for x in package if local(x.tag)=="manifest"),None)
        spine=next((x for x in package if local(x.tag)=="spine"),None)
        if manifest is None or spine is None:raise ValueError("EPUB has no readable manifest/spine.")
        for x in manifest:
            if local(x.tag)!="item":continue
            ref=target(rootfile,attr(x,"href"));ident=attr(x,"id")
            if not ident or not ref:continue
            member=(ref[0],attr(x,"media-type"),set(attr(x,"properties").split()))
            self.manifest[ident]=member;self.by_path[ref[0]]=member
        for x in spine:
            if local(x.tag)!="itemref":continue
            item=self.manifest.get(attr(x,"idref"))
            if not item:raise ValueError("EPUB spine references an unknown manifest resource.")
            p,media,props=item
            if media not in XHTML_TYPES and not p.lower().endswith((".xhtml",".html",".htm")):
                self.warn("Unsupported non-XHTML spine resource retained as a warning: "+p)
                continue
            if p in self.spine:
                self.warn("Repeated spine resource retained once: "+p);continue
            self.spine.append(p)
        if not self.spine:raise ValueError("EPUB has no readable XHTML spine. Image-only or fixed-layout non-XHTML books need another conversion method.")
        # Report DRM on text resources (font obfuscation does not block XHTML).
        if "META-INF/encryption.xml" in self.members:
            enc=self.parse("META-INF/encryption.xml")
            encrypted=set()
            for x in enc.iter():
                if local(x.tag)=="cipherreference":
                    r=target("",attr(x,"uri"))
                    if r:encrypted.add(r[0])
            if any(p in encrypted for p in self.spine):raise ValueError("EPUB contains encrypted XHTML (DRM). Provide an unencrypted authorized copy.")
            if encrypted:self.warn("EPUB declares encrypted/obfuscated resources; only accessible content is read.")
        # EPUB 3 page list; EPUB 2 NCX pageList as a fallback or additional evidence.
        for p,media,props in self.manifest.values():
            if "nav" in props:
                nav=self.parse(p)
                for x in nav.iter():
                    if local(x.tag)=="nav" and "page-list" in types(x):
                        for a in x.iter():
                            if local(a.tag)=="a" and text(a):self.add_page(p,attr(a,"href"),text(a),"page-list")
        ncx=self.manifest.get(attr(spine,"toc"))
        if ncx is None:ncx=next((v for v in self.manifest.values() if v[1]=="application/x-dtbncx+xml"),None)
        if ncx:
            p=ncx[0];nav=self.parse(p)
            for block in nav.iter():
                if local(block.tag)!="pagelist":continue
                for item in block.iter():
                    if local(item.tag)!="pagetarget":continue
                    label=next((text(x) for x in item if local(x.tag)=="navlabel"),"")
                    ref=next((attr(x,"src") for x in item if local(x.tag)=="content"),"")
                    if label and ref:self.add_page(p,ref,label,"NCX pageList")
        # Preserve linked supplementary XHTML (e.g. detached notes).
        queue=list(self.spine)
        for p in queue:
            self.check()
            doc=self.parse(p);self.documents[p]=doc
            found=defaultdict(int)
            for x in doc.iter():
                for ident in set(filter(None,(attr(x,"id"),attr(x,"name") if local(x.tag)=="a" else ""))):found[ident]+=1
            self.ids[p]=set(found);self.duplicates[p]={k for k,v in found.items() if v>1}
            for a in doc.iter():
                if local(a.tag)!="a":continue
                loc=target(p,attr(a,"href"))
                if not loc or loc[0] in queue:continue
                item=self.by_path.get(loc[0])
                if not item or item[1] not in XHTML_TYPES or "nav" in item[2]:continue
                if len(self.supplementary)>=64:
                    self.warn("Limit reached for linked supplemental XHTML documents; review unresolved links.");continue
                queue.append(loc[0]);self.supplementary.add(loc[0])
        self.order=queue
        for p,frag in self.page_map:
            if p not in self.documents or frag and (frag not in self.ids[p] or frag in self.duplicates[p]):
                self.warn(f"Unresolved/ambiguous EPUB page-list target: {p}#{frag}")
    def add_page(self,base,href,label,origin):
        pos=target(base,href)
        label=clean_label(label)
        if pos and label and (label,origin) not in self.page_map[pos]:self.page_map[pos].append((label,origin))
    def page(self,path,node=None,frag=""):
        # Page-list target and inline pagebreak can corroborate or conflict.
        labels=list(self.page_map.get((path,frag),[])) if frag or node is None else []
        if frag and frag in self.duplicates[path]:return None
        if node is not None and ("pagebreak" in types(node) or "doc-pagebreak" in attr(node,"role").split()):
            val=clean_label(attr(node,"title") or attr(node,"aria-label") or text(node))
            if val:labels.append((val,"pagebreak"))
            elif not labels:labels.append(("","pagebreak"))
        if not labels:return None
        key=(path,frag) if frag or node is None else (path,id(node))
        if key in self.emitted_pages:return None
        self.emitted_pages.add(key)
        values=list(dict.fromkeys(v for v,_ in labels if v));origins=list(dict.fromkeys(o for _,o in labels))
        normalized=list(dict.fromkeys(normalize_page(v) for v in values))
        if len(normalized)==1:
            label=normalized[0];msg=f"[Página do EPUB ({' + '.join(origins)}): {label}]"
        elif values:
            label=None;msg=f"[Página do EPUB: conflitante — {' / '.join(values)}]"
            self.warn(f"Conflicting EPUB page labels at {path}#{frag}: {' / '.join(values)}")
        else:
            label=None;msg="[Página do EPUB: número não identificado]"
            self.warn(f"EPUB pagebreak without a label at {path}#{frag}")
        self.page_records.append({"file":path,"fragment":frag or None,"label":label,"origin":origins,"candidates":values})
        return Break(msg)
    def image(self,path,node):
        alt=attr(node,"alt")
        pos=target(path,attr(node,"src") or attr(node,"href"))
        if self.options.get("no_images",True):return esc(alt,True) if alt else ""
        if not pos or pos[0] not in self.members or Path(pos[0]).suffix.lower() not in IMAGE_EXT:
            self.warn("Image not extracted (external, missing or unsupported): "+(attr(node,"src") or attr(node,"href"))[:200])
            return esc(alt,True) if alt else ""
        name=pos[0]
        if name not in self.images:
            ext=Path(name).suffix.lower();file=self.stage/"epub-images"/("img-"+hashlib.sha256(name.encode()).hexdigest()[:20]+ext)
            file.parent.mkdir(exist_ok=True)
            try:file.write_bytes(self.read(name))
            except (ValueError,RuntimeError) as exc:
                self.warn(f"Image unavailable: {name}: {exc}");return esc(alt,True) if alt else ""
            self.images[name]=file.relative_to(self.stage).as_posix()
        return '<img src="'+html.escape(self.images[name],quote=True)+'" alt="'+html.escape(alt,quote=True)+'" />'
    def link(self,path,href):
        if not href:return None
        pos=target(path,href)
        if pos and pos[0] in self.documents and (not pos[1] or pos[1] in self.ids[pos[0]] and pos[1] not in self.duplicates[pos[0]]):
            return "#"+anchor_id(*pos)
        try:u=urlsplit(href)
        except ValueError:return None
        if u.scheme.lower() in ("http","https","mailto"):return href
        self.warn(f"Unresolved or unsupported EPUB link in {path}: {href[:200]}")
        return None

def wrap(parts,left,right):
    """Close/reopen markup across authentic source page markers."""
    if not left and not right:return parts
    out=[];buf=[]
    def flush():
        if buf:
            v="".join(buf)
            if v.strip():out.append(left+v+right)
            else:out.append(v)
            buf.clear()
    for p in parts:
        if isinstance(p,Break):flush();out.append(p)
        else:buf.append(p)
    flush();return out

BLOCKS={"p","div","section","article","aside","header","footer","main","figure","figcaption","address","dl","dt","dd","blockquote","ul","ol","li","table","tbody","thead","tfoot","tr","td","th","caption","pre","nav"}
HTML_BLOCKS={"blockquote","ul","ol","li","table","tbody","thead","tfoot","tr","td","th","caption","dl","dt","dd","pre"}
SKIP={"head","script","style","noscript","iframe","object","embed","video","audio"}
def render(book,path,node,html_mode=False,pre=False):
    book.check()
    tag=local(node.tag)
    if tag in SKIP or tag=="nav" and types(node)&{"page-list","landmarks"}:return []
    frag=attr(node,"id") or (attr(node,"name") if tag=="a" else "")
    prefix=[]
    pb=book.page(path,node,frag)
    if pb:prefix.append(pb)
    if frag and frag not in book.duplicates[path] and (path,frag) not in book.emitted_ids:
        book.emitted_ids.add((path,frag));prefix.append('<a id="'+anchor_id(path,frag)+'"></a>')
    is_pagebreak="pagebreak" in types(node) or "doc-pagebreak" in attr(node,"role").split()
    if is_pagebreak:
        label=clean_label(attr(node,"title") or attr(node,"aria-label") or text(node))
        if not text(node) or normalize_page(clean_label(text(node)))==normalize_page(label):return prefix
    if tag=="img" or tag=="image":return prefix+[book.image(path,node)]
    if tag=="br":return prefix+["<br />" if html_mode else "  \n"]
    if tag=="hr":return prefix+["\n\n---\n\n" if not html_mode else "<hr />"]
    inside_html=html_mode or tag in HTML_BLOCKS
    preserve=pre or tag in ("pre","code")
    pieces=[esc(node.text or "",inside_html,preserve)]
    for child in node:
        pieces.extend(render(book,path,child,inside_html,preserve))
        pieces.append(esc(child.tail or "",inside_html,preserve))
    if tag=="a":
        dest=book.link(path,attr(node,"href"))
        if dest:pieces=wrap(pieces,'<a href="'+html.escape(dest,quote=True)+'">','</a>')
    styles=[]
    style=attr(node,"style").lower()
    if book.options.get("bold",True) and (tag in ("b","strong") or re.search(r"font-weight\s*:\s*(?:bold|[6-9]00)\b",style)):styles.append("strong")
    if book.options.get("italic",True) and (tag in ("i","em","cite") or re.search(r"font-style\s*:\s*italic\b",style)):styles.append("em")
    if book.options.get("underline",True) and (tag=="u" or re.search(r"text-decoration(?:-line)?\s*:[^;]*underline",style)):styles.append("u")
    if book.options.get("scripts",True) and tag in ("sup","sub"):styles.append(tag)
    if tag=="code":styles.append("code")
    for t in styles:pieces=wrap(pieces,"<"+t+">","</"+t+">")
    if re.fullmatch(r"h[1-6]",tag):
        pieces=wrap(pieces,"<"+tag+">","</"+tag+">") if html_mode else wrap(pieces,"\n\n"+"#"*int(tag[1])+" ","\n\n")
    elif tag in HTML_BLOCKS or html_mode and tag in BLOCKS:
        t=tag if tag in HTML_BLOCKS or tag=="p" else "div"
        attrs=""
        for key in ("start","value","colspan","rowspan"):
            v=attr(node,key)
            if re.fullmatch(r"[1-9]\d{0,4}",v):attrs+=" "+key+'="'+v+'"'
        pieces=wrap(pieces,("<"+t+attrs+">"),"</"+t+">")
        if not html_mode:pieces=["\n\n"]+pieces+["\n\n"]
    elif tag in BLOCKS:pieces=["\n\n"]+pieces+["\n\n"]
    return prefix+pieces

def convert_epub(source,stage,options,emit=print,stop=None):
    stage=Path(stage);source=Path(source)
    with zipfile.ZipFile(source) as z:
        book=Book(z,stage,options,stop,emit);book.load()
        out=[]
        for i,p in enumerate(book.order,1):
            book.check();root=book.documents[p]
            body=next((x for x in root.iter() if local(x.tag)=="body"),None)
            if body is None:raise ValueError("EPUB spine document has no XHTML body: "+p)
            supplementary=" | Suplementar" if p in book.supplementary else ""
            out.append(f"\n\n[Seção EPUB: {i} | Arquivo: {clean_label(p)}{supplementary}]\n\n")
            out.append('<a id="'+anchor_id(p)+'"></a>\n\n')
            event=book.page(p)
            if event:out.append("\n\n"+event.value+"\n\n")
            for part in render(book,p,body):
                out.append("\n\n"+part.value+"\n\n" if isinstance(part,Break) else part)
            out.append("\n\n")
            emit(f"EPUB section {i}/{len(book.order)}: {p}")
        for p,frag in book.page_map:
            if (p,frag) not in book.emitted_pages:
                book.warn(f"Declared page boundary was not emitted: {p}#{frag}; verify source.")
        body="".join(out).strip()+"\n"
        if not book.page_records:book.warn("EPUB contains no identified static page boundaries. Section locators are not printed pages.")
        else:book.warn("EPUB page labels come from embedded navigation/markers; verify the cited edition. No editorial numbers were invented.")
        values=dict(book.meta)
        values.setdefault("title",source.stem)
        if "source" in values:values["epub_source"]=values.pop("source")
        values.update(source=source.name,converter="Native EPUB",app_name="Foliomark",app_version="5.8",converted=datetime.date.today().isoformat(),
                      performance_profile=options.get("performance_profile","Academic"),section_count=len(book.order),
                      epub_page_breaks=book.page_records,epub_spine=book.order,pagination="declared EPUB boundaries only; section locators are not physical pages")
        if options.get("yaml",True):body="---\n"+"\n".join(k+": "+json.dumps(v,ensure_ascii=False) for k,v in values.items())+"\n---\n\n"+body
        file=stage/"document.md";file.write_text(body,encoding="utf-8")
        return Result(file,len(book.order),len(book.page_records),book.warnings)
