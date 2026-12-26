"""Windows GUI entry point; no command prompt. Startup errors remain visible."""
try:
    from marker_desktop import main
    main()
except Exception:
    import traceback
    from tkinter import Tk, messagebox
    root=Tk()
    root.withdraw()
    messagebox.showerror("Foliomark - Startup error",traceback.format_exc(),parent=root)
    root.destroy()
