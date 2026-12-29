"""Foliomark 5.9 - local document conversion and validation."""
import os
import json
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import queue
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import importlib.util
from pdf_tools import inspect_pdf, parse_rules, page_labels, page_list, editorial_at, MARKERS, DISPLAY_MARKERS, strip_style, yaml_frontmatter, normalize_display_markers
import tkinter as tk
from tkinter import ttk, filedialog
from ui_dialogs import Dialogs, BG, PANEL, FIELD, FG, MUTED, ACCENT
from output_tools import unique_destination, publish_retry, JobStage, recover_publication
from performance import PROFILES, DESCRIPTIONS, policy, Timings
from ocr_languages import installed_languages, resolve_languages, ordered_languages, auto_models, model_label
from runtime_paths import app_dir, is_frozen, pdf_worker, start_child, bundled_tessdata
from layout_policy import MODES as PDF_LAYOUT_MODES, MODE_HELP as PDF_LAYOUT_HELP, normalize_mode

FORMATS = {".pdf", ".docx", ".xlsx", ".pptx", ".epub", ".html", ".htm",
           ".png", ".jpg", ".jpeg", ".webp", ".tiff", ".tif"}
PAGE_RE = re.compile(r"^\{(\d+)\}-{48}[ \t]*$", re.M)
HERE = app_dir()


def find_marker():
    name = "marker_single.exe" if os.name == "nt" else "marker_single"
    candidates = [Path(sys.executable).parent / name,
                  HERE / ".marker-venv" / "Scripts" / name,
                  HERE / ".venv" / "Scripts" / name,
                  Path("C:/Marker/.venv/Scripts") / name]
    found = shutil.which("marker_single")
    if found:
        candidates.append(Path(found))
    return next((str(p) for p in candidates if p.is_file()), "")


def find_light_ocr():
    try:
        from hybrid_ocr import find_tesseract
        return find_tesseract()
    except ImportError:return ""


def console_python():
    """Use console Python for captured child stdout, even when GUI uses pythonw."""
    p=Path(sys.executable)
    if os.name=="nt" and p.name.lower()=="pythonw.exe":
        candidate=p.with_name("python.exe")
        if candidate.is_file():return str(candidate)
    return str(p)


def llm_python():
    """Prefer the bundled worker; in source mode reuse an existing PDF environment."""
    if is_frozen():return str(pdf_worker())
    candidates=[HERE / ".pdf-venv" / "Scripts" / "python.exe"]
    if os.getenv("LOCALAPPDATA"):
        candidates.append(Path(os.environ["LOCALAPPDATA"]) / "pdf_para_md" / "Scripts" / "python.exe")
    return str(next((p for p in candidates if p.is_file()),Path(console_python())))


def build_command(exe, src, stage, options):
    engine=options.get("engine","Marker")
    if engine != "Marker":
        key="pymupdf4llm" if engine=="PyMuPDF4LLM" else "columns"
        if is_frozen():
            worker=pdf_worker()
            if not worker.is_file():
                raise RuntimeError("Missing FoliomarkWorker.exe. Extract the entire portable ZIP again.")
            cmd=[str(worker),"--pdf-worker",key,str(src),str(stage)]
        else:
            cmd=[llm_python() if key=="pymupdf4llm" else console_python(),str(HERE/"alternate_engine.py"),key,str(src),str(stage)]
        if key=="pymupdf4llm":
            cmd.extend(["--layout-mode",normalize_mode(options.get("pdf_layout_mode","full"))])
        if options["no_images"]: cmd.append("--no-images")
        if options["headers"]: cmd.append("--headers")
        if options["footers"]: cmd.append("--footers")
        return cmd
    cmd = [str(exe), str(src), "--output_dir", str(stage),
           "--output_format", "markdown", "--mode", options["mode"]]
    for key, flag in [("pages", "--paginate_output"),
                      ("headers", "--keep_pageheader_in_output"),
                      ("footers", "--keep_pagefooter_in_output"),
                      ("no_images", "--disable_image_extraction")]:
        if options[key]:
            cmd.append(flag)
    return cmd


def terminate_tree(proc):
    if proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            with start_child(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=subprocess.CREATE_NO_WINDOW) as killer:
                try:killer.wait(timeout=10)
                except subprocess.TimeoutExpired:killer.kill()
        else:
            os.killpg(proc.pid, signal.SIGTERM)
    except (OSError, subprocess.TimeoutExpired):
        pass
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            if os.name != "nt":
                os.killpg(proc.pid, signal.SIGKILL)
            else:
                proc.kill()
        except OSError:
            pass


class Engine:
    def __init__(self, events):
        self.events = events
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.processes = {}

    def emit(self, *args):
        self.events.put(args)

    def cancel(self):
        self.stop.set()
        with self.lock:
            active = list(self.processes.values())
        for proc in active:
            terminate_tree(proc)

    def run_process(self, ident, source, cmd, issues=None, env_extra=None):
        """Capture engine stdout without a console and track process for cancellation."""
        env=os.environ.copy()
        env.update(PYTHONIOENCODING="utf-8",PYTHONUNBUFFERED="1")
        if env_extra:env.update(env_extra)
        kwargs={"creationflags":subprocess.CREATE_NO_WINDOW} if os.name=="nt" else {"start_new_session":True}
        with self.lock:
            if self.stop.is_set():return -1,"Cancelled"
            internal=is_frozen() and Path(cmd[0]).resolve()==pdf_worker().resolve()
            proc=start_child(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                             text=True,encoding="utf-8",errors="replace",env=env,internal=internal,**kwargs)
            self.processes[ident]=proc
        recent=[]
        try:
            with proc.stdout:
                for raw in proc.stdout:
                    line=raw.strip()
                    if not line:continue
                    recent.append(line)
                    if len(recent)>60:recent.pop(0)
                    self.emit("log",f"{source.name}: {line}")
                    progress=re.search(r"Page (\d+)/(\d+) completed",line)
                    if progress:self.emit("state",ident,f"Converting {progress[1]}/{progress[2]}")
                    if issues is not None and "WARNING:" in line:issues.append(line)
            return proc.wait(),"\n".join(recent)
        finally:
            with self.lock:self.processes.pop(ident,None)
            if proc.poll() is None:terminate_tree(proc)

    def run_ocr(self, ident, source, exe, crop, out):
        if self.stop.is_set():raise RuntimeError("Cancelled")
        # Input is raster-only; force OCR when available. On older Marker builds
        # without the switch, retry without it (raster pages still require OCR).
        command=[str(exe),str(crop),"--output_dir",str(out),"--output_format","markdown",
                 "--mode","fast","--paginate_output","--disable_image_extraction","--keep_pageheader_in_output","--keep_pagefooter_in_output","--force_ocr"]
        code,tail=self.run_process(ident,source,command)
        if code and not self.stop.is_set() and "force_ocr" in tail.lower() and re.search(r"no such option|unrecognized|unknown option",tail,re.I):
            self.emit("log",f"{source.name}: Marker does not accept --force_ocr; retrying raster-only input.")
            shutil.rmtree(out);out.mkdir()
            code,tail=self.run_process(ident,source,command[:-1])
        if self.stop.is_set():raise RuntimeError("Cancelled")
        if code:raise RuntimeError(f"Marker OCR exited with code {code}. See session log.")
        files=list(out.rglob("*.md"))
        if len(files)!=1:raise RuntimeError(f"Expected one OCR Markdown output, found {len(files)}.")
        return files[0].read_text(encoding="utf-8-sig")

    def run_light_ocr(self,ident,source,exe,image,out,psm,dpi,language):
        if self.stop.is_set():raise RuntimeError("Cancelled")
        result=out.with_suffix(".tsv")
        result.unlink(missing_ok=True)
        cmd=[str(exe),str(image),str(out),"-l",language,"--psm",str(psm),"--dpi",str(dpi),"tsv"]
        ocr_settings={"OMP_THREAD_LIMIT":"1"}
        data=bundled_tessdata(exe)
        if data is not None:ocr_settings["TESSDATA_PREFIX"]=str(data)
        code,tail=self.run_process(ident,source,cmd,env_extra=ocr_settings)
        if self.stop.is_set():raise RuntimeError("Cancelled")
        if code or not result.is_file():
            raise RuntimeError(f"Tesseract failed (code {code}); check executable and installed OCR languages ({language}). {tail[-350:]}")
        return result.read_text(encoding="utf-8-sig")


    def convert(self, job, exe, root, options):
        ident, source, rules, dest = job
        status = "Error"
        result = ""
        if self.stop.is_set():
            self.emit("done", ident, "Cancelled", "")
            return
        self.emit("state", ident, "Converting")
        times=Timings()
        def timed(name,fn,*args,**kwargs):
            with times.measure(name):return fn(*args,**kwargs)
        try:
            info=None
            is_pdf=source.suffix.lower()==".pdf"
            issues=[]
            if is_pdf:
                self.emit("state",ident,"Analyzing PDF")
                try:
                    info=timed("PDF preflight",inspect_pdf,source,keep_analysis=True)
                    self.emit("analysis",ident,info.count,info.columns)
                    for page_plan in info.structural:
                        self.emit("log",f"{source.name}: Page {page_plan['physical']} preflight: {page_plan['reason']}.")
                    self.emit("log",f"{source.name}: PDF has {info.count} pages; page labels present: {sum(bool(l) for l in info.labels)}.")
                    if info.columns:
                        issues.append("Possible multiple columns: "+page_list(info.columns)+". Check reading order.")
                    if info.no_text:
                        issues.append("Missing or short text layer: "+page_list(info.no_text)+". OCR may be required.")
                    if rules and max(rules)>info.count:
                        raise ValueError("A printed-page rule starts after the last physical page.")
                    for physical in rules:
                        label=info.labels[physical-1]
                        if rules[physical] is not None and label and label!=str(rules[physical]):
                            self.emit("log",f"{source.name}: label {label} and manual printed-page anchor {rules[physical]} differ on physical page {physical}; they will be shown separately.")
                except ImportError:
                    if options.get("engine","Marker")!="Marker":
                        raise RuntimeError("Install pymupdf in the interface Python environment.")
                    issues.append("PyMuPDF is not installed: PDF page count and labels could not be verified.")
                if self.stop.is_set():
                    self.emit("done",ident,"Cancelled","")
                    return
                self.emit("state",ident,"Converting")
            actual=dict(options)
            if info:
                actual["structural_pages"]=[v["physical"] for v in info.structural]
                actual["_analysis_cache"]=info.analysis_cache
                actual["_source_texts"]=info.texts
                actual["_risk_pages"]=set()
            self.emit("log",f"{source.name}: performance profile {actual.get('performance_profile','Custom')}.")
            if options["engine"]=="Automatic":
                actual["engine"]={".epub":"EPUB - native",".docx":"DOCX - native"}.get(source.suffix.lower()) or ("Marker" if not is_pdf or (info and info.no_text and not options.get("ocr_assist",True)) else "PyMuPDF4LLM")
                if actual["engine"]=="Marker" and is_pdf and info and info.no_text:
                    self.emit("log",f"{source.name}: Short/missing text layer -> Marker for whole-document OCR (selective OCR disabled).")
                    if actual["mode"]=="no_ocr":
                        actual["mode"]="fast"
                        self.emit("log",f"{source.name}: Switched to fast mode because OCR is required.")
            if actual["engine"]=="Marker" and (exe is None or not exe.is_file()):
                raise RuntimeError("Marker is required for this document. Locate marker_single.exe in the interface.")
            if actual["engine"]=="PyMuPDF4LLM" and not is_frozen() and llm_python()==console_python() and importlib.util.find_spec("pymupdf4llm") is None:
                import pymupdf
                if not callable(getattr(pymupdf,"to_markdown",None)):
                    raise RuntimeError("Install PyMuPDF 2.x and pymupdf4llm==2.3 in the interface environment.")
            self.emit("log",f"{source.name}: engine {actual['engine']}"+(f" ({actual['mode']})" if actual["engine"]=="Marker" else ""))
            if actual["engine"]=="PyMuPDF4LLM":
                self.emit("log",f"PyMuPDF4LLM {'bundled worker' if is_frozen() else 'Python'}: {llm_python()}")
                self.emit("log",f"{source.name}: PDF layout requested: {actual.get('pdf_layout_mode','full')}.")
            with JobStage(root) as staged:
                stage = staged.temp
                native_epub=actual["engine"]=="EPUB - native"
                native_docx=actual["engine"]=="DOCX - native"
                if native_docx and source.suffix.lower()!=".docx":
                    raise ValueError("Native DOCX accepts DOCX files only.")
                if native_epub:
                    from epub_engine import convert_epub
                    book=timed("Native EPUB conversion",convert_epub,source,stage,actual,
                               lambda line:self.emit("log",f"{source.name}: {line}"),self.stop)
                    issues.extend(book.warnings)
                    self.emit("log",f"{source.name}: {book.sections} EPUB section(s), {book.pages} declared page boundary marker(s).")
                    code=0
                elif native_docx:
                    from docx_engine import convert_docx
                    document=timed("Native DOCX conversion",convert_docx,source,stage,actual,
                                  lambda line:self.emit("log",f"{source.name}: {line}"),self.stop)
                    issues.extend(document.warnings)
                    self.emit("log",f"{source.name}: {document.sections} DOCX section(s), {document.pages} saved layout boundary/boundaries. No verified printed page numbers assigned.")
                    code=0
                else:
                    cmd = build_command(exe, source, stage, actual)
                    code,tail=timed("Main conversion",self.run_process,ident,source,cmd,issues)
                    if actual["engine"]=="PyMuPDF4LLM":
                        for line in tail.splitlines():
                            if line.startswith("PDF layout report: "):
                                try:actual["pdf_layout_report"]=json.loads(line[len("PDF layout report: "):])
                                except (ValueError,TypeError):pass
                    if code and source.suffix.lower()==".docx" and "cannot load library" in tail.lower() and "weasyprint" in tail.lower():
                        raise RuntimeError("Marker's WeasyPrint native libraries are missing/unreachable. Select Automatic or DOCX - native to convert without Office/WeasyPrint.")
                if self.stop.is_set():
                    status = "Cancelled"
                elif code != 0:
                    raise RuntimeError(f"Engine returned exit code {code}; see the session log.")
                else:
                    candidates = list(stage.rglob("*.md"))
                    if len(candidates) != 1:
                        raise RuntimeError(f"Expected one Markdown file, found {len(candidates)}.")
                    md = candidates[0]
                    if options["pages"] and not (native_epub or native_docx):
                        original=md.read_text(encoding="utf-8")
                        validated=original
                        if is_pdf and info and options.get("quality",True):
                            from quality_tools import audit_document
                            self.emit("state",ident,"Cross-validation")
                            try:
                                validated,audit_warnings=timed("Cross-validation",audit_document,source,original,actual,
                                    lambda line:self.emit("log",f"{source.name}: {line}"),self.stop)
                                issues.extend(audit_warnings)
                            except Exception as exc:
                                issues.append(f"Cross-validation unavailable: {exc}. Engine output retained.")
                        if is_pdf and info and actual["engine"]=="PyMuPDF4LLM" and actual.get("ocr_assist",True) and not self.stop.is_set():
                            from hybrid_ocr import hybrid_assist
                            self.emit("state",ident,"OCR validation")
                            marker_cb=(lambda crop,out:timed("  Marker OCR calls",self.run_ocr,ident,source,exe,crop,out)) if actual.get("marker_fallback",True) and exe is not None and exe.is_file() else None
                            tess_path=actual.get("tesseract_exe","")
                            tess=Path(tess_path) if tess_path else None
                            language=actual.get("ocr_language","eng")
                            light_cb=(lambda image,out,psm,dpi:timed("  Tesseract calls",self.run_light_ocr,ident,source,tess,image,out,psm,dpi,language)) if tess is not None and tess.is_file() else None
                            self.emit("log",f"{source.name}: OCR language: {language}; Tesseract: {str(tess) if light_cb else 'not available'}; Marker fallback: {'enabled' if marker_cb else 'unavailable/disabled'}.")
                            try:
                                validated,report,ocr_warnings=timed("Selective OCR",hybrid_assist,source,validated,actual,light_cb,marker_cb,
                                    lambda line:self.emit("log",f"{source.name}: {line}"),self.stop)
                                if light_cb:
                                    report["tesseract_languages"]=language.split("+")
                                    report["language_mode"]=actual.get("ocr_language_mode","manual")
                                actual["ocr_report"]=report
                                issues.extend(ocr_warnings)
                                if options["numbering"]!="Física" and not self.stop.is_set():
                                    from folio_ocr import review_folios
                                    folio_report,folio_warnings=timed("Folio OCR",review_folios,source,info,rules,light_cb,marker_cb,
                                        lambda line:self.emit("log",f"{source.name}: {line}"),self.stop,mode=actual.get("folio_mode","precision"))
                                    actual["folio_ocr_report"]=folio_report
                                    issues.extend(folio_warnings)
                            except Exception as exc:
                                issues.append(f"Selective OCR could not finish ({exc}); main conversion retained.")
                        converted,count,warnings=timed("Page labeling",page_labels,validated,rules,is_pdf,info,options.get("labels",False),True,options["numbering"],trusted_physical=actual["engine"]!="Marker")
                        issues.extend(warnings)
                        converted=strip_style(converted,options["bold"],options["italic"])
                        from quality_tools import strip_html_styles
                        converted=strip_html_styles(converted,options)
                        if options["yaml"]:
                            converted=yaml_frontmatter(source,actual["engine"],info,actual,rules)+converted.lstrip()
                        if converted!=original:
                            md.write_text(converted,encoding="utf-8")
                        self.emit("log",f"{source.name}: {count} page markers.")
                    elif is_pdf:
                        issues.append("Pagination is disabled: physical page correspondence was not verified.")
                    # Keep conversion results and present warnings in the session only.
                    for warning in dict.fromkeys(issues):
                        self.emit("log",f"WARNING - {source.name}: {warning}")
                    note=bool(issues)
                    if self.stop.is_set():
                        status = "Cancelled"
                    else:
                        try:
                            dest,image_count=timed("Publishing",publish_retry,md,stage,dest,source,
                                lambda line:self.emit("log",f"{source.name}: {line}"))
                        except Exception as exc:
                            # Retain the entire finished output (including images).
                            try:
                                recovery=staged.retain(md,source)
                                self.emit("log",f"RECOVERY - {source.name}: conversion preserved; use Recover save: {recovery}")
                            except Exception as recovery_exc:
                                self.emit("log",f"RECOVERY - {source.name}: output retained in {stage}; manifest error: {recovery_exc}")
                            self.emit("log",f"ERROR - {source.name}: publication failed: {exc}")
                            self.emit("done",ident,"Save failed (recoverable)",str(md))
                            return
                        result=str(dest)
                        if image_count:self.emit("log",f"{source.name}: {image_count} linked image asset(s) saved beside Markdown.")
                        status = "Completed (review)" if note else "Completed"
                        self.emit("log", f"Saved: {result}")
        except Exception as exc:
            if self.stop.is_set():
                status = "Cancelled"
            else:
                self.emit("log", f"ERROR in {source.name}: {exc}")
        finally:
            self.emit("log",f"{source.name}: Timing (OCR calls included in their parent stages): {times.summary()} | Total: {times.total():.2f}s.")
        self.emit("done", ident, status, result)

    def run(self, jobs, exe, root, options, workers):
        batch_time=Timings()
        try:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = [pool.submit(self.convert, j, exe, root, options) for j in jobs]
                for f in futures:
                    f.result()
        finally:
            self.emit("log",f"Session elapsed time: {batch_time.total():.2f}s for {len(jobs)} document(s); {workers} parallel job(s).")
            self.emit("finished")


class App:
    def __init__(self, root):
        self.root = root
        root.title("Foliomark 5.9")
        root.geometry("1180x850")
        root.minsize(800, 540)
        root.configure(bg=BG)
        self.fullscreen=False
        self.dialogs=Dialogs(root)
        global messagebox, simpledialog
        messagebox=simpledialog=self.dialogs
        root.report_callback_exception=self.report_callback_exception
        root.bind("<F11>",lambda e:self.toggle_fullscreen())
        root.bind("<Escape>",lambda e:self.exit_fullscreen())
        root.bind("<F8>",lambda e:self.view_log())
        self.items = {}
        self.paths = set()
        self.serial = 0
        self.events = queue.Queue()
        self.engine = None
        self.busy = False
        self.total = self.completed = 0
        self.outcomes = {}
        self.controls = []
        self.exe = tk.StringVar(value=find_marker())
        self.tesseract_exe=tk.StringVar(value=find_light_ocr())
        self.ocr_language=tk.StringVar(value="Auto")
        self.profile=tk.StringVar(value="Academic")
        self.ocr_audit=tk.BooleanVar(value=False)
        self.marker_fallback=tk.BooleanVar(value=True)
        self.ocr_consensus=tk.BooleanVar(value=False)
        self.output = tk.StringVar(value=str(Path.home() / "Documents" / "Markdown"))
        self.mode = tk.StringVar(value="fast")
        self.motor = tk.StringVar(value="Automatic")
        self.pdf_layout = tk.StringVar(value="Adaptive")
        self.engine_summary = tk.StringVar(value="Engine: Automatic")
        self.labels = tk.BooleanVar(value=False)
        self.numbering=tk.StringVar(value="Both")
        self.yaml=tk.BooleanVar(value=True)
        self.bold=tk.BooleanVar(value=True)
        self.italic=tk.BooleanVar(value=True)
        self.underline=tk.BooleanVar(value=True)
        self.scripts=tk.BooleanVar(value=True)
        self.quality=tk.BooleanVar(value=True)
        self.autofix=tk.BooleanVar(value=True)
        self.restore=tk.BooleanVar(value=True)
        self.headings=tk.BooleanVar(value=True)
        self.lists=tk.BooleanVar(value=True)
        self.notes=tk.BooleanVar(value=True)
        self.ocr_assist=tk.BooleanVar(value=True)
        self.workers = tk.StringVar(value="1")
        self.pages = tk.BooleanVar(value=True)
        self.headers = tk.BooleanVar(value=False)
        self.footers = tk.BooleanVar(value=False)
        self.no_images = tk.BooleanVar(value=True)
        self.recursive = tk.BooleanVar(value=True)
        self.status = tk.StringVar(value="Ready to add documents.")
        self.setup()
        # Start maximized within Windows' work area (taskbar stays visible).
        # True fullscreen is still available with F11.
        self.set_fullscreen(False)
        if hasattr(root, "drop_target_register"):
            from tkinterdnd2 import DND_FILES
            self.tree.drop_target_register(DND_FILES)
            self.tree.dnd_bind("<<Drop>>", self.on_drop)
        self.root.after(90, self.poll)
        self.root.protocol("WM_DELETE_WINDOW", self.close)

    def report_callback_exception(self,exc_type,exc,tb):
        # The GUI has no console. Make callback errors visible in the session.
        import traceback
        detail="".join(traceback.format_exception(exc_type,exc,tb))
        if hasattr(self,"log"):self.log_line(detail)
        self.dialogs.showerror("Unexpected application error",str(exc))

    def set_fullscreen(self,enabled):
        self.fullscreen=bool(enabled)
        try:
            self.root.attributes("-fullscreen",self.fullscreen)
        except tk.TclError:
            if enabled:
                try:self.root.state("zoomed")
                except tk.TclError:pass
            self.fullscreen=False
        if not self.fullscreen:
            try:self.root.state("zoomed")
            except tk.TclError:
                try:self.root.attributes("-zoomed",True)
                except tk.TclError:pass
        if hasattr(self,"screen_button"):
            self.screen_button.configure(text="Exit full screen (Esc)" if self.fullscreen else "Full screen (F11)")

    def toggle_fullscreen(self):
        self.set_fullscreen(not self.fullscreen)

    def exit_fullscreen(self):
        if self.fullscreen:self.set_fullscreen(False)

    def setup(self):
        s=ttk.Style(self.root)
        s.theme_use("clam")
        border="#394554"; button="#263443"; hover="#34485e"; selected="#23456f"
        s.configure(".",font=("Segoe UI",10),background=BG,foreground=FG,
                    fieldbackground=FIELD,bordercolor=border,troughcolor=FIELD,
                    lightcolor=border,darkcolor=border,focuscolor=ACCENT)
        s.configure("TFrame",background=BG)
        s.configure("TLabel",background=BG,foreground=FG)
        s.configure("Muted.TLabel",background=BG,foreground=MUTED)
        s.configure("TLabelframe",background=BG,bordercolor=border,relief="solid",padding=9)
        s.configure("TLabelframe.Label",background=BG,foreground=FG,font=("Segoe UI",10,"bold"))
        s.configure("TEntry",fieldbackground=FIELD,foreground=FG,insertcolor=FG,padding=5)
        s.configure("TCombobox",fieldbackground=FIELD,background=button,foreground=FG,
                    arrowcolor=FG,selectbackground=selected,selectforeground=FG,padding=4)
        s.map("TCombobox",fieldbackground=[("readonly",FIELD),("disabled",PANEL)],foreground=[("disabled","#8290a0"),("readonly",FG)],
              background=[("active",hover),("disabled",PANEL)],arrowcolor=[("disabled","#8290a0"),("active",FG)])
        self.root.option_add("*TCombobox*Listbox.background",FIELD)
        self.root.option_add("*TCombobox*Listbox.foreground",FG)
        self.root.option_add("*TCombobox*Listbox.selectBackground",selected)
        self.root.option_add("*TCombobox*Listbox.selectForeground",FG)
        s.configure("TCheckbutton",background=BG,foreground=FG,indicatorbackground=FIELD,
                    indicatorforeground=FG,indicatormargin=5)
        s.map("TCheckbutton",background=[("active",BG)],foreground=[("disabled","#788697")],
              indicatorbackground=[("selected",ACCENT),("disabled",PANEL)])
        s.configure("TButton",background=button,foreground=FG,padding=(10,5),bordercolor=border)
        s.map("TButton",background=[("active",hover),("pressed",selected),("disabled",PANEL)],foreground=[("disabled","#788697")])
        s.configure("Primary.TButton",background="#3479d5",foreground="white",font=("Segoe UI",10,"bold"),padding=(15,7))
        s.map("Primary.TButton",background=[("active","#4389e8"),("pressed","#255ca4"),("disabled","#25384f")],foreground=[("disabled","#8b9db3")])
        s.configure("Treeview",rowheight=29,fieldbackground=FIELD,background=FIELD,foreground=FG,bordercolor=border)
        s.map("Treeview",background=[("selected",selected)],foreground=[("selected","white")])
        s.configure("Treeview.Heading",background=PANEL,foreground=FG,font=("Segoe UI",10,"bold"),padding=6)
        s.map("Treeview.Heading",background=[("active",hover)])
        s.configure("Vertical.TScrollbar",background=button,troughcolor=FIELD,arrowcolor=FG)
        s.map("Vertical.TScrollbar",background=[("active",hover)])
        s.configure("Horizontal.TProgressbar",background=ACCENT,troughcolor=FIELD,bordercolor=border)
        s.configure("TNotebook",background=BG,bordercolor=border,tabmargins=(0,0,0,0))
        s.configure("TNotebook.Tab",background=PANEL,foreground=MUTED,padding=(14,7))
        s.map("TNotebook.Tab",background=[("selected",FIELD),("active",hover)],foreground=[("selected",FG)])
        shell=ttk.Frame(self.root,padding=(14,10))
        shell.pack(fill="both",expand=True)
        titlebar=ttk.Frame(shell)
        titlebar.pack(fill="x")
        ttk.Label(titlebar,text="Foliomark 5.9",font=("Segoe UI",17,"bold")).pack(side="left")
        ttk.Button(titlebar,text="Close",command=self.close).pack(side="right",padx=(8,0))
        self.screen_button=ttk.Button(titlebar,text="Full screen (F11)",command=self.toggle_fullscreen)
        self.screen_button.pack(side="right")
        ttk.Button(titlebar,text="View log (F8)",command=self.view_log).pack(side="right",padx=6)
        self.copy_log_button=ttk.Button(titlebar,text="Copy log",command=self.copy_log)
        self.copy_log_button.pack(side="right")
        ttk.Label(shell,text="Preserving sources, empowering research."+(" • Drag files into the queue" if hasattr(self.root,"drop_target_register") else ""),style="Muted.TLabel").pack(anchor="w",pady=(0,9))
        config = ttk.Frame(shell)
        config.pack(fill="x", pady=(0, 10))
        config.columnconfigure(1, weight=1)
        for idx, (label, var, cmd) in enumerate([
            ("Marker executable", self.exe, self.pick_exe),
            ("Tesseract executable",self.tesseract_exe,self.pick_tesseract),
            ("Destination folder", self.output, self.pick_output)
        ]):
            ttk.Label(config, text=label).grid(row=idx, column=0, sticky="w", padx=(0, 12), pady=4)
            entry = ttk.Entry(config, textvariable=var)
            entry.grid(row=idx, column=1, sticky="ew", pady=4)
            self.controls.append(entry)
            self.btn(config, "Browse…", cmd).grid(row=idx, column=2, padx=(8, 0))
        # Reserve the bottom controls before giving remaining space to the
        # tabs. Queue, settings and log never compete for vertical space.
        ttk.Label(shell,textvariable=self.status).pack(side="bottom",anchor="w")
        self.progress = ttk.Progressbar(shell,mode="determinate",maximum=1)
        self.progress.pack(side="bottom",fill="x",pady=(7,4))
        footer = ttk.Frame(shell)
        footer.pack(side="bottom",fill="x",pady=(7,0))
        self.start_button = ttk.Button(footer,text="Start conversion",style="Primary.TButton",command=self.start)
        self.start_button.pack(side="left")
        self.cancel_button = ttk.Button(footer,text="Cancel",command=self.cancel,state="disabled")
        self.cancel_button.pack(side="left",padx=6)
        ttk.Button(footer,text="Open destination",command=self.open_output).pack(side="right")
        self.btn(footer,"Recover save…",self.recover_save).pack(side="right",padx=6)
        ttk.Label(footer,textvariable=self.engine_summary,style="Muted.TLabel").pack(side="left",padx=10)
        self.notebook=ttk.Notebook(shell)
        self.notebook.pack(fill="both",expand=True)
        documents=ttk.Frame(self.notebook,padding=7)
        settings=ttk.Frame(self.notebook,padding=7)
        self.log_tab=ttk.Frame(self.notebook,padding=7)
        self.notebook.add(documents,text="Documents")
        self.notebook.add(settings,text="Conversion settings")
        self.notebook.add(self.log_tab,text="Session log")
        actions = ttk.Frame(documents)
        actions.pack(fill="x", pady=(0, 7))
        for label, cmd in [("Add files", self.pick_files),
                           ("Add folder", self.pick_folder),
                           ("Remove", self.remove),
                           ("Clear queue", self.clear)]:
            self.btn(actions, label, cmd).pack(side="left", padx=(0, 6))
        rec = ttk.Checkbutton(actions, text="Include subfolders", variable=self.recursive)
        rec.pack(side="right")
        self.controls.append(rec)
        actions2=ttk.Frame(documents)
        actions2.pack(fill="x",pady=(0,7))
        for label,cmd in [("Printed page numbers…",self.set_offset),("Analyze PDF",self.analyze_selected),("Validate existing MD",self.validate_existing)]:
            self.btn(actions2,label,cmd).pack(side="left",padx=(0,6))
        tableframe = ttk.Frame(documents)
        tableframe.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(tableframe, columns=("name","folder","layout","editorial","state"), show="headings", height=4)
        for col, label, width in [("name","Document",210),("folder","Source folder",260),("layout","PDF / layout",160),("editorial","Printed-page rules",130),("state","Status",180)]:
            self.tree.heading(col, text=label)
            self.tree.column(col, width=width, minwidth=75, stretch=col in ("name","folder"),
                             anchor="center" if col == "editorial" else "w")
        scroll = ttk.Scrollbar(tableframe, orient="vertical", command=self.tree.yview)
        hs=ttk.Scrollbar(tableframe,orient="horizontal",command=self.tree.xview)
        self.tree.configure(yscrollcommand=scroll.set,xscrollcommand=hs.set)
        tableframe.rowconfigure(0,weight=1)
        tableframe.columnconfigure(0,weight=1)
        self.tree.grid(row=0,column=0,sticky="nsew")
        scroll.grid(row=0,column=1,sticky="ns")
        hs.grid(row=1,column=0,sticky="ew")
        self.tree.bind("<Double-1>", lambda e: self.open_result())
        self.tree.tag_configure("success", foreground="#70d9a2")
        self.tree.tag_configure("warning", foreground="#ffcd80")
        self.tree.tag_configure("error", foreground="#ff9696")
        # Scrolling settings remains accessible even with Windows high DPI.
        cv=tk.Canvas(settings,background=BG,highlightthickness=0)
        sv=ttk.Scrollbar(settings,orient="vertical",command=cv.yview)
        sh=ttk.Scrollbar(settings,orient="horizontal",command=cv.xview)
        cv.configure(yscrollcommand=sv.set,xscrollcommand=sh.set)
        settings.rowconfigure(0,weight=1)
        settings.columnconfigure(0,weight=1)
        cv.grid(row=0,column=0,sticky="nsew")
        sv.grid(row=0,column=1,sticky="ns")
        sh.grid(row=1,column=0,sticky="ew")
        settings_content=ttk.Frame(cv)
        settings_window=cv.create_window(0,0,window=settings_content,anchor="nw")
        def resize_settings(event=None):
            width=max(cv.winfo_width(),settings_content.winfo_reqwidth())
            if int(float(cv.itemcget(settings_window,"width")))!=width:
                cv.itemconfigure(settings_window,width=width)
            cv.configure(scrollregion=cv.bbox("all"))
        settings_content.bind("<Configure>",resize_settings)
        cv.bind("<Configure>",resize_settings)
        opts = ttk.LabelFrame(settings_content, text="Conversion")
        opts.pack(fill="x", pady=2)
        ttk.Label(opts,text="Engine").grid(row=0,column=0,sticky="w")
        motor=ttk.Combobox(opts,textvariable=self.motor,values=("Automatic","PyMuPDF4LLM","EPUB - native","DOCX - native","Marker","PyMuPDF - columns"),state="readonly",width=19)
        motor.grid(row=0,column=1,sticky="w",padx=(8,16))
        motor.bind("<<ComboboxSelected>>",lambda e:self.update_motor())
        ttk.Label(opts,text="Marker mode").grid(row=0,column=2,sticky="w")
        self.mode_box=ttk.Combobox(opts,textvariable=self.mode,values=("fast","no_ocr","balanced","vllm"),state="readonly",width=12)
        self.mode_box.grid(row=0,column=3,sticky="w",padx=(8,16))
        ttk.Label(opts,text="Parallel jobs").grid(row=0,column=4,sticky="w")
        workers=ttk.Combobox(opts,textvariable=self.workers,values=("1","2","3","4","6","8"),state="readonly",width=5)
        workers.grid(row=0,column=5,sticky="w",padx=8)
        self.controls.extend([motor,self.mode_box,workers])
        ttk.Label(opts,text="Page numbering").grid(row=1,column=0,sticky="w",pady=(6,0))
        numbering=ttk.Combobox(opts,textvariable=self.numbering,values=("Both","Editorial","Physical"),state="readonly",width=13)
        numbering.grid(row=1,column=1,sticky="w",padx=8,pady=(6,0))
        self.controls.append(numbering)
        self.numbering_box=numbering
        ttk.Label(opts,text="OCR languages").grid(row=1,column=2,sticky="w",pady=(6,0))
        self.language_box=ttk.Entry(opts,textvariable=self.ocr_language,width=18)
        self.language_box.grid(row=1,column=3,sticky="ew",padx=8,pady=(6,0))
        self.controls.append(self.language_box)
        self.languages_button=self.btn(opts,"Choose…",self.choose_ocr_languages)
        self.languages_button.grid(row=1,column=4,columnspan=2,sticky="w",pady=(6,0))
        ttk.Label(opts,text="Performance profile").grid(row=2,column=0,sticky="w",pady=(8,0))
        self.profile_box=ttk.Combobox(opts,textvariable=self.profile,values=("Academic","Fast","Balanced","Precision","Custom"),state="readonly",width=15)
        self.profile_box.grid(row=2,column=1,sticky="w",padx=8,pady=(8,0))
        self.profile_box.bind("<<ComboboxSelected>>",lambda e:self.apply_profile())
        self.controls.append(self.profile_box)
        self.profile_help=ttk.Label(opts,text=DESCRIPTIONS["Academic"],foreground=MUTED,wraplength=550)
        self.profile_help.grid(row=2,column=2,columnspan=4,sticky="w",pady=(8,0))
        ttk.Label(opts,text="PDF layout").grid(row=3,column=0,sticky="w",pady=(8,0))
        self.pdf_layout_box=ttk.Combobox(opts,textvariable=self.pdf_layout,values=tuple(PDF_LAYOUT_MODES),state="readonly",width=18)
        self.pdf_layout_box.grid(row=3,column=1,sticky="w",padx=8,pady=(8,0))
        self.pdf_layout_box.bind("<<ComboboxSelected>>",lambda e:self.update_motor())
        self.controls.append(self.pdf_layout_box)
        self.pdf_layout_help=ttk.Label(opts,text=PDF_LAYOUT_HELP["Adaptive"],foreground=MUTED,wraplength=550)
        self.pdf_layout_help.grid(row=3,column=2,columnspan=4,sticky="w",pady=(8,0))
        checks=ttk.Frame(opts)
        checks.grid(row=4,column=0,columnspan=6,sticky="ew",pady=(4,0))
        for j in range(3):checks.columnconfigure(j,weight=1)
        for idx,(label,var) in enumerate([("Keep headers",self.headers),("Keep footers",self.footers),
                                         ("Do not extract images",self.no_images),("Keep italics",self.italic),
                                         ("Keep bold",self.bold),("Include YAML metadata",self.yaml),
                                         ("Include PDF labels",self.labels),("Keep underlining",self.underline),
                                         ("Keep superscript/subscript",self.scripts),
                                         ("Cross-validation",self.quality),("Conservative repairs",self.autofix),
                                         ("Restore font styles",self.restore),("Detect headings",self.headings),
                                         ("Separate list items",self.lists),("Flag possible footnotes",self.notes),("Selective OCR (Tesseract)",self.ocr_assist),
                                         ("Audit scanned pages",self.ocr_audit),("Marker fallback",self.marker_fallback),
                                         ("Confirm audit text with Marker",self.ocr_consensus)]):
            b=ttk.Checkbutton(checks,text=label,variable=var)
            b.grid(row=idx//3,column=idx%3,sticky="w",padx=(0,8),pady=2)
            self.controls.append(b)
            if idx==2:self.images_box=b
            if idx==3:self.italic_box=b
            if idx==4:self.bold_box=b
            if idx==15:self.ocr_box=b
            if idx==16:self.audit_box=b
            if idx==17:self.fallback_box=b
            if idx==18:self.consensus_box=b
            if idx in (16,17,18):b.configure(command=self.custom_profile)
        self.motor_help=ttk.Label(opts,foreground=MUTED,font=("Segoe UI",9),wraplength=760)
        self.motor_help.grid(row=5,column=0,columnspan=6,sticky="w",pady=(8,0))
        self.update_motor()
        logframe = self.log_tab
        self.log = tk.Text(logframe,height=5,wrap="word",font=("Consolas",9),bg=FIELD,fg=FG,insertbackground=FG,selectbackground="#23456f",selectforeground="white",relief="flat",state="disabled",highlightthickness=0,padx=8,pady=6)
        ls = ttk.Scrollbar(logframe,command=self.log.yview)
        self.log.configure(yscrollcommand=ls.set)
        self.log.pack(side="left",fill="both",expand=True)
        ls.pack(side="right",fill="y")

    def view_log(self):
        self.notebook.select(self.log_tab)

    def copy_log(self):
        value=self.log.get("1.0","end-1c")
        if not value.strip():return
        self.root.clipboard_clear()
        self.root.clipboard_append(value)
        self.root.update_idletasks()
        self.copy_log_button.configure(text="Copied")
        self.root.after(1600,lambda:self.copy_log_button.configure(text="Copy log"))

    def btn(self,parent,label,cmd):
        b=ttk.Button(parent,text=label,command=cmd)
        self.controls.append(b)
        return b

    def pick_exe(self):
        value=filedialog.askopenfilename(parent=self.root,title="Locate marker_single.exe",filetypes=[("Executable","*.exe"),("All files","*")])
        if value: self.exe.set(value)

    def pick_tesseract(self):
        value=filedialog.askopenfilename(parent=self.root,title="Locate tesseract.exe",filetypes=[("Executable","*.exe"),("All files","*")])
        if value:self.tesseract_exe.set(value)

    def choose_ocr_languages(self):
        try:
            models=ordered_languages(installed_languages(self.tesseract_exe.get().strip().strip('"')))
        except ValueError as exc:
            messagebox.showerror("OCR languages",str(exc))
            return
        win=tk.Toplevel(self.root)
        win.withdraw()
        win.title("OCR languages")
        win.configure(bg=BG)
        win.transient(self.root)
        win.minsize(380,300)
        frame=ttk.Frame(win,padding=14);frame.pack(fill="both",expand=True)
        ttk.Label(frame,text="Recognition languages",font=("Segoe UI",15,"bold")).pack(anchor="w")
        ttk.Label(frame,text="Choose multiple languages for the same document, or use Auto to load all installed language packs.",
                  wraplength=410,justify="left").pack(anchor="w",pady=(6,10))
        listframe=ttk.Frame(frame);listframe.pack(fill="both",expand=True)
        box=tk.Listbox(listframe,selectmode="multiple",exportselection=False,height=min(13,max(4,len(models))),
                       background=FIELD,foreground=FG,selectbackground="#23456f",selectforeground="white",
                       relief="flat",highlightthickness=0,font=("Segoe UI",10),activestyle="none")
        scroll=ttk.Scrollbar(listframe,command=box.yview);box.configure(yscrollcommand=scroll.set)
        box.pack(side="left",fill="both",expand=True);scroll.pack(side="right",fill="y")
        try:current,_=resolve_languages(self.ocr_language.get(),models);selected=set(current.split("+"))
        except ValueError:selected=set(auto_models(models))
        for i,code in enumerate(models):
            box.insert("end",model_label(code))
            if code in selected:box.selection_set(i)
        foot=ttk.Frame(frame);foot.pack(fill="x",pady=(12,0))
        def use_auto():
            self.ocr_language.set("Auto");win.destroy()
        def use_selected():
            codes=[models[i] for i in box.curselection()]
            if not codes:
                self.dialogs.showerror("OCR languages","Select at least one language or use Auto.",parent=win)
                return
            self.ocr_language.set("+".join(codes));win.destroy()
        ttk.Button(foot,text="Use Auto",command=use_auto).pack(side="left")
        ttk.Button(foot,text="Cancel",command=win.destroy).pack(side="right")
        ttk.Button(foot,text="Use selected",style="Primary.TButton",command=use_selected).pack(side="right",padx=6)
        win.bind("<Escape>",lambda e:win.destroy())
        win.update_idletasks()
        x=max(0,self.root.winfo_rootx()+(self.root.winfo_width()-win.winfo_reqwidth())//2)
        y=max(0,self.root.winfo_rooty()+(self.root.winfo_height()-win.winfo_reqheight())//2)
        win.geometry(f"+{x}+{y}")
        win.deiconify();win.lift();win.wait_visibility();win.grab_set();box.focus_set()
        self.root.wait_window(win)

    def pick_output(self):
        value=filedialog.askdirectory(parent=self.root,title="Destination folder")
        if value: self.output.set(value)

    def pick_files(self):
        patterns=" ".join("*"+x for x in sorted(FORMATS))
        self.add(filedialog.askopenfilenames(parent=self.root,title="Add documents",filetypes=[("Supported documents",patterns),("All files","*")]))

    def on_drop(self, event):
        if self.busy: return
        files=[]
        for item in self.root.tk.splitlist(event.data):
            p=Path(item)
            if p.is_dir():
                files.extend(x for x in (p.rglob("*") if self.recursive.get() else p.glob("*")) if x.is_file())
            else:
                files.append(p)
        self.add(files)

    def pick_folder(self):
        folder=filedialog.askdirectory(parent=self.root,title="Add documents from a folder")
        if folder:
            path=Path(folder)
            files=path.rglob("*") if self.recursive.get() else path.glob("*")
            self.add(p for p in files if p.is_file())

    def add(self, paths):
        if self.busy: return
        for x in paths:
            p=Path(x).resolve()
            key=os.path.normcase(str(p))
            if not p.is_file() or p.suffix.lower() not in FORMATS or key in self.paths: continue
            self.serial+=1
            ident=str(self.serial)
            self.paths.add(key)
            self.items[ident]={"path":p,"rules":{},"result":""}
            self.tree.insert("","end",iid=ident,values=(p.name,str(p.parent),"Not analyzed" if p.suffix.lower()==".pdf" else "-","-","Queued"))
        self.status.set(f"{len(self.items)} document(s) queued.")

    def remove(self):
        if self.busy: return
        for ident in self.tree.selection():
            self.paths.discard(os.path.normcase(str(self.items[ident]["path"])))
            self.items.pop(ident)
            self.tree.delete(ident)
        self.status.set(f"{len(self.items)} document(s) queued.")

    def clear(self):
        if self.busy: return
        self.tree.delete(*self.tree.get_children())
        self.items.clear()
        self.paths.clear()
        self.status.set("Queue is empty.")
        self.progress.configure(value=0)

    def selected_pdf(self):
        sel=self.tree.selection()
        if len(sel)!=1 or self.items[sel[0]]["path"].suffix.lower()!=".pdf":
            messagebox.showinfo("PDF","Select exactly one PDF from the queue.")
            return None
        return sel[0]

    def set_offset(self):
        ident=self.selected_pdf()
        if ident is None:return
        current=self.items[ident]["rules"]
        initial="; ".join(f"{p}:{n if n is not None else chr(45)}" for p,n in current.items())
        value=simpledialog.askstring("Printed page numbering by section",
            "Enter physical page:printed page. Example: 2:48; 10:1; 15:iv\n"
            "Use 2:- to resume automatic detection from physical page 2.\n"
            "Before the first rule, automatic detection is used when available.\n"
            "A single number defines physical page 1. Leave empty to remove the rules.",
            initialvalue=initial,parent=self.root)
        if value is None:return
        try: rules=parse_rules(value)
        except ValueError as exc:
            messagebox.showerror("Invalid rule",str(exc))
            return
        self.items[ident]["rules"]=rules
        self.tree.set(ident,"editorial","; ".join(f"{p}:{n if n is not None else chr(45)}" for p,n in rules.items()) or "-")

    def analyze_selected(self):
        ident=self.selected_pdf()
        if ident is None:return
        source=self.items[ident]["path"]
        self.status.set("Analyzing PDF…")
        def work():
            try:
                info=inspect_pdf(source)
                self.events.put(("analysis",ident,info.count,info.columns))
                labels=[f"{i+1} → {v}" for i,v in enumerate(info.labels) if v]
                printed=[f"{i+1} → {v} ({ {'lido':'read','ponta':'edge inference','deduzido':'inferred','isolado':'unconfirmed','ausente':'missing'}.get(o,o) })" for i,(v,o) in enumerate(info.printed) if v]
                msg=f"{source.name}: {info.count} physical pages."
                msg+="\nPossible multiple columns: "+(page_list(info.columns) if info.columns else "not detected")
                msg+="\nShort/missing text layer: "+(page_list(info.no_text) if info.no_text else "not detected")
                msg+="\nPDF labels (not proof of printed numbering): "+(", ".join(labels[:25]) or "none")
                if len(labels)>25:msg+=f" … (+{len(labels)-25})"
                msg+="\nPrinted page numbers (verify inferred values): "+(", ".join(printed[:25]) or "not identified")
                self.events.put(("analysis_message",msg))
            except Exception as exc:
                self.events.put(("analysis_message",f"Analysis failed: {exc}. Install pymupdf if needed."))
        threading.Thread(target=work,daemon=True).start()

    def validate_existing(self):
        ident=self.selected_pdf()
        if ident is None:return
        md=filedialog.askopenfilename(parent=self.root,title="Corresponding Markdown",filetypes=[("Markdown","*.md")])
        if not md:return
        source=self.items[ident]["path"]
        self.status.set("Validating existing Markdown…")
        def work():
            try:
                info=inspect_pdf(source)
                text=Path(md).read_text(encoding="utf-8-sig")
                # Accept both Marker originals and labels created by the desktop versions.
                normalized,inferred=normalize_display_markers(text)
                _,count,warnings=page_labels(normalized,{},True,info,False)
                message=f"PDF: {info.count} pages | MD: {count} markers."
                if warnings:message+="\n"+"\n".join(warnings)
                else:message+="\nMarkers match the count and sequence. This does not guarantee textual fidelity."
                if info.columns:message+="\nPossible multiple columns: "+page_list(info.columns)
                if inferred:message+="\nEditorial markers were associated by position, not an explicit physical number."
                message+="\nNo files were changed."
                self.events.put(("analysis_message",message))
            except Exception as exc:
                self.events.put(("analysis_message",f"Validation failed: {exc}"))
        threading.Thread(target=work,daemon=True).start()

    def apply_profile(self):
        name=self.profile.get()
        if name in PROFILES:
            settings=PROFILES[name]
            self.ocr_audit.set(settings["ocr_audit"])
            self.marker_fallback.set(settings["marker_fallback"])
            self.ocr_consensus.set(settings["ocr_consensus"])
        self.profile_help.configure(text=DESCRIPTIONS[name])
        self.update_motor()

    def custom_profile(self):
        self.profile.set("Custom")
        self.profile_help.configure(text=DESCRIPTIONS["Custom"])
        self.update_motor()

    def update_motor(self):
        engine=self.motor.get()
        uses_pdf=engine in ("Automatic","PyMuPDF4LLM")
        self.engine_summary.set("Engine: "+engine+(" | "+self.profile.get()+" | "+self.pdf_layout.get() if uses_pdf else ""))
        self.pdf_layout_help.configure(text=PDF_LAYOUT_HELP[self.pdf_layout.get()])
        marker=engine in ("Marker","Automatic")
        if not self.busy:
            self.mode_box.configure(state="readonly" if marker else "disabled")
            self.numbering_box.configure(state="disabled" if engine in ("EPUB - native","DOCX - native") else "readonly")
            self.profile_box.configure(state="readonly" if uses_pdf else "disabled")
            self.pdf_layout_box.configure(state="readonly" if uses_pdf else "disabled")
            self.images_box.configure(state="disabled" if engine=="PyMuPDF - columns" else "normal")
            self.bold_box.configure(state="normal")
            self.italic_box.configure(state="normal")
            ocr_state="normal" if engine in ("Automatic","PyMuPDF4LLM") else "disabled"
            for control in (self.ocr_box,self.audit_box,self.fallback_box,self.consensus_box,self.language_box,self.languages_button):control.configure(state=ocr_state)
        descriptions={
            "Automatic":"PyMuPDF4LLM for PDFs; native DOCX and EPUB; Marker for other formats.",
            "DOCX - native":"Offline WordprocessingML extraction; source notes, tables and last saved layout boundaries (not verified printed pages). No Office or extra dependencies.",
            "EPUB - native":"Offline XHTML/spine extraction with declared page breaks, internal links and metadata. No invented pagination.",
            "Marker":"Whole-document Marker for PDFs, Office and other formats. Export Office to PDF for reliable printed page numbering.",
            "PyMuPDF4LLM":"PDF text extraction with isolated columns. Tesseract reads suspicious areas; scanned-page audit compares independent OCR lines. Marker handles unresolved targets.",
            "PyMuPDF - columns":"Simple PDF text extraction, no OCR or images. Styles may be restored when supported by the source."
        }
        self.motor_help.configure(text=descriptions[engine])

    def log_line(self,line):
        self.log.configure(state="normal")
        self.log.insert("end",line+"\n")
        # Limit memory use: registro é apenas temporário.
        if int(self.log.index("end-1c").split(".")[0])>2500:
            self.log.delete("1.0","501.0")
        self.log.see("end")
        self.log.configure(state="disabled")

    def set_busy(self, busy):
        self.busy=busy
        for c in self.controls:
            c.configure(state="disabled" if busy else ("readonly" if isinstance(c,ttk.Combobox) else "normal"))
        self.start_button.configure(state="disabled" if busy else "normal")
        self.cancel_button.configure(state="normal" if busy else "disabled")
        if not busy:self.update_motor()

    def recover_save(self):
        if self.busy:return
        name=filedialog.askopenfilename(parent=self.root,title="Select the Foliomark recovery manifest",
            initialdir=self.output.get() or None,filetypes=[("Foliomark recovery","foliomark-recovery.json"),("JSON file","*.json")])
        if not name:return
        root=filedialog.askdirectory(parent=self.root,title="Choose a destination for the recovered file",initialdir=self.output.get() or None)
        if not root:return
        try:
            path,n=recover_publication(name,root,self.log_line)
            self.log_line(f"Recovered: {path} ({n} image asset(s)). No engine was rerun.")
            messagebox.showinfo("Saved",f"Recovered Markdown:\n{path}\n\nThe recovery folder remains available. You may delete it after verifying the result.",parent=self.root)
        except Exception as exc:
            messagebox.showerror("Recovery failed",str(exc),parent=self.root)

    def start(self):
        if self.busy or not self.items: return
        engine=self.motor.get()
        exe_value=self.exe.get().strip().strip('"')
        exe=Path(exe_value).expanduser().resolve() if exe_value else None
        if engine=="Marker" and (exe is None or not exe.is_file()):
            messagebox.showerror("Marker not found","Select marker_single.exe in the Scripts folder of the Marker environment.")
            return
        if engine in ("PyMuPDF4LLM","PyMuPDF - columns") and any(i["path"].suffix.lower()!=".pdf" for i in self.items.values()):
            messagebox.showerror("PDF engine","PyMuPDF engines accept PDFs only. Select Automatic for mixed formats.")
            return
        if engine=="EPUB - native" and any(i["path"].suffix.lower()!=".epub" for i in self.items.values()):
            messagebox.showerror("EPUB engine","Native EPUB accepts EPUB files only. Select Automatic for mixed formats.")
            return
        if engine=="DOCX - native" and any(i["path"].suffix.lower()!=".docx" for i in self.items.values()):
            messagebox.showerror("DOCX engine","Native DOCX accepts DOCX files only. Select Automatic for mixed formats.")
            return
        if engine!="Marker" and any(i["path"].suffix.lower()==".pdf" for i in self.items.values()) and importlib.util.find_spec("pymupdf") is None:
            messagebox.showerror("Missing dependency","Extract the complete portable ZIP again." if is_frozen() else "Install pymupdf in the same Python environment as this interface. See README.")
            return
        if not self.output.get().strip():
            messagebox.showerror("Destination","Choose a destination folder.")
            return
        root=Path(self.output.get()).expanduser().resolve()
        try: root.mkdir(parents=True,exist_ok=True)
        except OSError as e:
            messagebox.showerror("Invalid destination",str(e))
            return
        if engine in ("Marker","Automatic") and self.mode.get() in ("balanced","vllm") and not messagebox.askyesno("Advanced mode",
              "This mode may require llama.cpp or vLLM/Docker and additional setup. Continue?"):
            return
        tess_value=self.tesseract_exe.get().strip().strip('"')
        lang=self.ocr_language.get().strip()
        language_mode="not used"
        needs_ocr=(self.ocr_assist.get() and engine in ("Automatic","PyMuPDF4LLM")
                   and any(i["path"].suffix.lower()==".pdf" for i in self.items.values()))
        if needs_ocr:
            if not tess_value or not Path(tess_value).is_file():
                if not messagebox.askyesno("Tesseract not found","Install Tesseract OCR and select tesseract.exe for independent OCR. Continue without it? Marker can still assist planned regions if available and enabled."):
                    return
                lang=""
            else:
                try:lang,language_mode=resolve_languages(lang,installed_languages(tess_value))
                except ValueError as exc:
                    messagebox.showerror("OCR languages",str(exc))
                    return
        opts={"engine":engine,"mode":self.mode.get(),"pages":True,"headers":self.headers.get(),"footers":self.footers.get(),"no_images":self.no_images.get(),"labels":self.labels.get(),"numbering":{"Both":"Ambas","Editorial":"Editorial","Physical":"Física"}[self.numbering.get()],"bold":self.bold.get(),"italic":self.italic.get(),"yaml":self.yaml.get(),"quality":self.quality.get(),"autofix":self.autofix.get(),"restore":self.restore.get(),"underline":self.underline.get(),"scripts":self.scripts.get(),"headings":self.headings.get(),"lists":self.lists.get(),"notes":self.notes.get(),"ocr_assist":self.ocr_assist.get()}
        opts.update(pdf_layout_mode=normalize_mode(self.pdf_layout.get()),
                    tesseract_exe=tess_value,ocr_language=lang,ocr_language_mode=language_mode,
                    ocr_audit=self.ocr_audit.get(),marker_fallback=self.marker_fallback.get(),
                    ocr_consensus=self.ocr_consensus.get())
        opts=policy(self.profile.get(),opts)
        reserved=set()
        jobs=[]
        for ident,i in self.items.items():
            i["result"]=""
            jobs.append((ident,i["path"],i["rules"].copy(),unique_destination(root,i["path"],reserved)))
            self.tree.set(ident,"state","Queued")
            self.tree.item(ident,tags=())
        self.total=len(jobs)
        self.completed=0
        self.outcomes={}
        self.progress.configure(maximum=self.total,value=0)
        self.set_busy(True)
        self.status.set(f"0 of {self.total} finished")
        self.log_line("- New local conversion -")
        self.log_line("Runtime: portable Windows bundle" if is_frozen() else "Runtime: Python source")
        self.log_line(f"Performance profile: {opts['performance_profile']} (PDF workflow). EPUB and DOCX use native source locators.")
        if needs_ocr and lang:self.log_line(f"OCR languages ({language_mode}): {lang}. Models loaded together for each OCR read.")
        self.engine=Engine(self.events)
        threading.Thread(target=self.engine.run,args=(jobs,exe,root,opts,int(self.workers.get())),daemon=True).start()

    def cancel(self):
        if self.busy and self.engine:
            self.cancel_button.configure(state="disabled")
            self.status.set("Cancelling active processes…")
            self.engine.stop.set()
            threading.Thread(target=self.engine.cancel,daemon=True).start()

    def poll(self):
        for _ in range(150):
            try: event=self.events.get_nowait()
            except queue.Empty: break
            kind,*args=event
            if kind=="log": self.log_line(args[0])
            elif kind=="state": self.tree.set(args[0],"state",args[1])
            elif kind=="analysis":
                ident,count,cols=args
                if self.tree.exists(ident):
                    self.tree.set(ident,"layout",f"{count} pages / {len(cols)} warning(s)" if cols else f"{count} pages / no warnings")
            elif kind=="analysis_message":
                self.log_line(args[0])
                if not self.busy:self.status.set("Analysis complete; see session log.")
                if not self.busy:messagebox.showinfo("Analysis result",args[0],parent=self.root)
            elif kind=="done":
                ident,status,result=args
                self.items[ident]["result"]=result
                self.tree.set(ident,"state",status)
                tag="success" if status=="Completed" else "warning" if status!="Error" else "error"
                self.tree.item(ident,tags=(tag,))
                self.completed+=1
                self.outcomes[status]=self.outcomes.get(status,0)+1
                self.progress.configure(value=self.completed)
                self.status.set(f"{self.completed} of {self.total} finished")
            elif kind=="finished":
                self.set_busy(False)
                self.status.set("Finished - "+", ".join(f"{v} {k.lower()}" for k,v in self.outcomes.items()))
        self.root.after(90,self.poll)

    def open_path(self,p):
        try:
            if os.name=="nt": os.startfile(str(p))
            elif sys.platform=="darwin": subprocess.Popen(["open",str(p)])
            else: subprocess.Popen(["xdg-open",str(p)])
        except OSError as exc: messagebox.showerror("Unable to open",str(exc))

    def open_output(self):
        p=Path(self.output.get()).expanduser()
        if p.is_dir(): self.open_path(p)
        else: messagebox.showinfo("Destination","The folder does not exist yet.")

    def open_result(self):
        if self.busy: return
        selection=self.tree.selection()
        if selection:
            result=self.items[selection[0]]["result"]
            if result and Path(result).is_file(): self.open_path(Path(result))

    def close(self):
        if self.busy:
            if messagebox.askyesno("Conversion in progress","Cancel the conversion? The window will stay open until cancellation finishes."):
                self.cancel()
            return
        self.root.destroy()


def main():
    try:
        from tkinterdnd2 import TkinterDnD
        root=TkinterDnD.Tk()
    except (ImportError, tk.TclError, RuntimeError):
        root=tk.Tk()
    App(root)
    root.mainloop()

if __name__=="__main__":
    main()
