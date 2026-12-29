"""Resolve installed Tesseract language data; no downloads or guesses."""
import os
import re
import subprocess
from pathlib import Path
from runtime_paths import start_child, ocr_env

CODE=re.compile(r"(?:script/)?[A-Za-z][A-Za-z0-9_-]*")
EXCLUDED={"osd","equ"}
PREFERRED=("eng","por","spa","fra","deu","ita","lat")
NAMES={"eng":"English","por":"Portuguese","spa":"Spanish","fra":"French","deu":"German",
       "ita":"Italian","lat":"Latin","grc":"Ancient Greek","ell":"Greek",
       "heb":"Hebrew","ara":"Arabic","nld":"Dutch","rus":"Russian",
       "chi_sim":"Chinese (simplified)","chi_tra":"Chinese (traditional)",
       "jpn":"Japanese","kor":"Korean"}

def parse_languages(output):
    """Tesseract --list-langs has one model code per line after a header.
    OSD is an orientation model, not a general text recognition language."""
    found=[]
    for line in output.splitlines():
        value=line.strip()
        if CODE.fullmatch(value) and value.casefold() not in EXCLUDED and value not in found:
            found.append(value)
    return found

def installed_languages(executable):
    exe=Path(executable)
    if not exe.is_file():raise ValueError("Locate tesseract.exe first.")
    try:
        kw={"creationflags":subprocess.CREATE_NO_WINDOW} if os.name=="nt" else {}
        with start_child([str(exe),"--list-langs"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True,encoding="utf-8",errors="replace",env=ocr_env(exe),**kw) as proc:
            try:
                stdout,stderr=proc.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill();proc.communicate();raise
            result=subprocess.CompletedProcess(proc.args,proc.returncode,stdout,stderr)
    except (OSError,subprocess.TimeoutExpired) as exc:
        raise ValueError(f"Could not list Tesseract languages: {exc}") from exc
    if result.returncode:
        raise ValueError(f"Tesseract could not list its language models (exit {result.returncode}). Check the installation.")
    langs=parse_languages(result.stdout) or parse_languages(result.stderr)
    if not langs:raise ValueError("No recognition language models found. Install the required Tesseract language data.")
    return langs

def ordered_languages(langs):
    priority={x:i for i,x in enumerate(PREFERRED)}
    return sorted(langs,key=lambda x:(priority.get(x.casefold(),len(PREFERRED)),x.casefold()))

def auto_models(langs):
    # Avoid overlapping script-wide models in Auto when specific languages
    # exist; those models are always available to explicit selection.
    specific=[x for x in langs if not x.startswith("script/")]
    return ordered_languages(specific or langs)

def resolve_languages(requested,installed):
    """Auto loads all installed recognition languages (simultaneously).
    Explicit code lists can use +, comma, semicolon or spaces. Missing packs
    raise an actionable error; never silently substitute English.
    """
    raw=(requested or "").strip()
    if raw.casefold() in ("auto","auto (installed languages)"):
        chosen=auto_models(installed)
        if not chosen:raise ValueError("No recognition languages installed.")
        return "+".join(chosen),"auto"
    codes=[x for x in re.split(r"[+,;\s]+",raw) if x]
    if not codes or any(not CODE.fullmatch(x) for x in codes):
        raise ValueError("Use Auto or installed model codes, for example eng+por+fra.")
    by_code={v.casefold():v for v in installed}
    missing=[x for x in codes if x.casefold() not in by_code]
    if missing:
        raise ValueError("Language model(s) not installed: "+", ".join(missing)+". Detected models: "+", ".join(installed)+". Install the missing language data or choose installed languages.")
    chosen=list(dict.fromkeys(by_code[x.casefold()] for x in codes))
    return "+".join(chosen),"manual"

def model_label(code):
    return f"{NAMES[code]} ({code})" if code in NAMES else code
