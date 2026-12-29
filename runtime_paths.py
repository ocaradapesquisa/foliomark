"""Runtime paths, child process isolation and bundled OCR discovery."""
from contextlib import contextmanager
from pathlib import Path
import os
import subprocess
import sys
import threading

_spawn_lock = threading.RLock()


def is_frozen():
    return bool(getattr(sys, "frozen", False))


def app_dir():
    return Path(sys.executable).resolve().parent if is_frozen() else Path(__file__).resolve().parent


def pdf_worker():
    return app_dir() / "FoliomarkWorker.exe"


def bundled_tessdata(executable):
    """Use matching data for portable or separately installed Tesseract."""
    path = Path(executable).resolve().parent / "tessdata"
    return path if path.is_dir() else None


def ocr_env(executable):
    env = os.environ.copy()
    data = bundled_tessdata(executable)
    if data is not None:
        env["TESSDATA_PREFIX"] = str(data)
    return env


@contextmanager
def child_environment(cmd, env=None, internal=False):
    """Temporarily restore the Windows DLL search path for external programs.

    PyInstaller adds its private DLL directory to the process search path.
    Serialize process creation, then immediately restore the GUI's DLL path.
    The bundled worker is also a distinct PyInstaller application; start
    it with a clean bootloader environment.
    """
    result = dict(os.environ if env is None else env)
    if not is_frozen():
        yield result
        return
    result["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    base = getattr(sys, "_MEIPASS", "")
    if internal or os.name != "nt" or not base:
        with _spawn_lock:
            yield result
        return
    import ctypes
    key = os.path.normcase(os.path.normpath(base))
    result["PATH"] = os.pathsep.join(
        part for part in result.get("PATH", "").split(os.pathsep)
        if part and os.path.normcase(os.path.normpath(part)) != key
    )
    with _spawn_lock:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        set_directory = kernel32.SetDllDirectoryW
        set_directory.argtypes = [ctypes.c_wchar_p]
        set_directory.restype = ctypes.c_int
        if not set_directory(None):
            raise OSError(ctypes.get_last_error(), "Could not reset Windows DLL search path")
        try:
            yield result
        finally:
            if not set_directory(str(base)):
                raise OSError(ctypes.get_last_error(), "Could not restore Foliomark DLL search path")


def start_child(cmd, *, env=None, internal=False, **kwargs):
    with child_environment(cmd, env, internal) as child_env:
        return subprocess.Popen(cmd, env=child_env, **kwargs)
