"""Flat, non-overwriting document delivery. Only assets need per-document folders."""
from pathlib import Path
import os
import json
import tempfile
import re
import shutil
from urllib.parse import quote, unquote

IMAGE_EXT={".png",".jpg",".jpeg",".webp",".gif",".bmp",".tif",".tiff",".svg",".avif",".ico",".jbig2",".jp2"}

def assets_for(dest):
    return dest.with_name(dest.stem+"_assets")

def unique_destination(root,source,reserved):
    root=Path(root)
    existing={p.name.casefold() for p in root.iterdir()}
    n=1
    while True:
        base=source.stem if n==1 else f"{source.stem} ({n})"
        target=root/(base+".md")
        assets=assets_for(target)
        names={target.name.casefold(),assets.name.casefold()}
        if not names&existing and not {str(root/name).casefold() for name in names}&reserved:
            reserved.update(str(root/name).casefold() for name in names)
            return target
        n+=1

def rewrite_assets(text,md,stage,dest):
    """Rewrite only links resolving to actual image files in the job staging area.
    Never follow a link outside the temporary job directory."""
    md=Path(md); stage=Path(stage).resolve(); dest=Path(dest)
    assets=assets_for(dest)
    mapping={}
    def locate(raw):
        # Markdown relative links (with URL encoding or raw spaces).
        clean=unquote(raw.strip("<>")).replace("\\","/")
        if re.match(r"^(?:[a-z][a-z0-9+.-]*:|//|#)",clean,re.I):
            # Some converters emit an absolute Windows path. Only accept an
            # actual local file if its resolved path stays inside the stage.
            if not re.match(r"^[A-Za-z]:/",clean):return None
        candidate=Path(clean)
        options=[candidate] if candidate.is_absolute() else [md.parent/candidate,stage/candidate]
        for path in options:
            try:
                rel=path.resolve().relative_to(stage)
            except (OSError,ValueError):continue
            if not path.is_file() or path.suffix.lower() not in IMAGE_EXT:continue
            try:sub=path.resolve().relative_to(md.parent.resolve())
            except ValueError:sub=rel
            target=assets/sub
            if target in mapping and mapping[target]!=path.resolve():
                # Preserve relative stage path on an unusual collision.
                target=assets/rel
            mapping[target]=path.resolve()
            return quote(target.relative_to(dest.parent).as_posix(),safe="/")
        return None
    # Preserve the exact text of all links that are not generated image links.
    # PyMuPDF and Marker usually emit inline images. Group 2 includes titles,
    # so try the whole label first, then a standard quoted title suffix.
    def md_link(m):
        raw=m[2]; angle=raw.startswith("<")
        target=locate(raw)
        if target:return m[1]+target+m[3]
        t=re.fullmatch(r'(.+?)\s+("[^"]*"|\'[^\']*\')',raw)
        if t:
            target=locate(t[1])
            if target:return m[1]+target+" "+t[2]+m[3]
        return m[0]
    text=re.sub(r"(!\[[^\]\n]*\]\()(<[^>\n]+>|(?:[^()\n]|\([^()\n]*\))+)(\))",md_link,text)
    def html_link(m):
        target=locate(m[3])
        return m[1]+m[2]+target+m[2] if target else m[0]
    text=re.sub(r'(<img\b[^>\n]*?\bsrc\s*=\s*)(["\'])([^"\']+)\2',html_link,text,flags=re.I)
    # Reference-style image definitions can be emitted by some converters.
    refs={m[1].strip().casefold() for m in re.finditer(r"!\[[^\]\n]*\]\[([^\]\n]+)\]",text)}
    if refs:
        def definition(m):
            if m[2].strip().casefold() not in refs:return m[0]
            target=locate(m[3])
            return m[1]+target+m[4] if target else m[0]
        text=re.sub(r"(?m)^(\[([^\]\n]+)\]:\s*)(<[^>\n]+>|\S+)(.*)$",definition,text)
    return text,mapping

def publish_flat(md,stage,dest):
    """Publish one MD with exclusive creation. Roll back only files we created.
    Staging stays temporary; no metadata JSON or empty asset directory remains."""
    md=Path(md);dest=Path(dest);assets=assets_for(dest)
    text=md.read_text(encoding="utf-8-sig")
    text,mapping=rewrite_assets(text,md,stage,dest)
    made_assets=False;made_doc=False
    try:
        # On Windows exclusive create prevents races with another conversion.
        # Reserve the assets directory exclusively before writing images.
        if mapping:
            assets.mkdir();made_assets=True
            for target,source in mapping.items():
                target.parent.mkdir(parents=True,exist_ok=True)
                with source.open("rb") as fin,target.open("xb") as fout:shutil.copyfileobj(fin,fout)
        with dest.open("xb") as fout:
            made_doc=True
            fout.write(text.encode("utf-8"))
        return len(mapping)
    except BaseException:
        if made_doc:dest.unlink(missing_ok=True)
        if made_assets:shutil.rmtree(assets,ignore_errors=True)
        raise


def publish_retry(md,stage,dest,source,emit=lambda message:None):
    """Recheck at publication, not only before a potentially long conversion."""
    dest=Path(dest);source=Path(source);root=dest.parent
    for _ in range(100):
        names={p.name.casefold() for p in root.iterdir()}
        if dest.name.casefold() in names or assets_for(dest).name.casefold() in names:
            previous=dest
            dest=unique_destination(root,source,set())
            emit(f"Destination collision: {previous.name} -> {dest.name}. Conversion retained.")
        try:
            return dest,publish_flat(md,stage,dest)
        except FileExistsError:
            previous=dest
            dest=unique_destination(root,source,set())
            emit(f"Destination collision during save: {previous.name} -> {dest.name}. Retrying only publication.")
    raise FileExistsError("Could not allocate a free destination after 100 attempts.")

RECOVERY_MANIFEST="foliomark-recovery.json"

class JobStage:
    """Clean successful/cancelled jobs; retain completed data on publish failure."""
    def __init__(self,root):
        self.temp=Path(tempfile.mkdtemp(prefix=".foliomark-temp-",dir=root))
        self.keep=False
    def __enter__(self):return self
    def retain(self,md,source):
        # Set the flag FIRST: even a metadata write failure cannot delete data.
        self.keep=True
        payload={"format":"foliomark-recovery-v1","markdown":Path(md).relative_to(self.temp).as_posix(),"source":Path(source).name}
        (self.temp/RECOVERY_MANIFEST).write_text(json.dumps(payload,ensure_ascii=False),encoding="utf-8")
        return self.temp/RECOVERY_MANIFEST
    def __exit__(self,*args):
        if not self.keep:shutil.rmtree(self.temp,ignore_errors=True)

def recover_publication(manifest,root,emit=lambda message:None):
    """Retry a saved completed job without rerunning any engine."""
    manifest=Path(manifest).resolve()
    data=json.loads(manifest.read_text(encoding="utf-8"))
    if manifest.name!=RECOVERY_MANIFEST or data.get("format")!="foliomark-recovery-v1":
        raise ValueError("Select a valid Foliomark recovery manifest.")
    stage=manifest.parent
    md=(stage/data["markdown"]).resolve()
    if not md.is_relative_to(stage) or md.suffix.lower()!=".md" or not md.is_file():
        raise ValueError("The preserved Markdown is missing or outside the recovery directory.")
    source=Path(data["source"])
    if source.name!=str(source) or not source.stem or source.stem in (".",".."):
        raise ValueError("Invalid original filename in recovery manifest.")
    root=Path(root).resolve();root.mkdir(parents=True,exist_ok=True)
    if root.is_relative_to(stage):raise ValueError("Choose a destination outside the recovery directory.")
    return publish_retry(md,stage,unique_destination(root,source,set()),source,emit)
