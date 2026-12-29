"""Windowed application and optional GUI smoke test."""
import sys
import multiprocessing
import traceback

def main():
    multiprocessing.freeze_support()
    if len(sys.argv) == 3 and sys.argv[1] == "--gui-selftest":
        import json
        from pathlib import Path
        target = Path(sys.argv[2])
        root = None
        result = {"passed": False}
        try:
            from tkinterdnd2 import TkinterDnD
            from marker_desktop import App
            root = TkinterDnD.Tk()
            app = App(root)
            root.update_idletasks()
            result = {"passed": True, "title": root.title(),
                      "drag_and_drop": bool(hasattr(root, "drop_target_register"))}
        except Exception:
            result["error"] = traceback.format_exc()
        finally:
            if root is not None:
                root.destroy()
            target.write_text(json.dumps(result, indent=2), encoding="utf-8")
        return 0 if result["passed"] else 1
    try:
        from marker_desktop import main as launch
        launch()
        return 0
    except Exception:
        from tkinter import Tk, messagebox
        root = Tk()
        root.withdraw()
        messagebox.showerror("Foliomark - Startup error", traceback.format_exc(), parent=root)
        root.destroy()
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
