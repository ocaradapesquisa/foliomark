"""Console worker. The GUI captures its stdout; no separate console is shown."""
import sys
import multiprocessing

def main():
    multiprocessing.freeze_support()
    if sys.stdout is not None:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    if sys.stderr is not None:
        sys.stderr.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    action = sys.argv.pop(1) if len(sys.argv) > 1 else None
    if action == "--pdf-worker":
        from alternate_engine import main as convert
        convert()
        return 0
    if action == "--selftest":
        from selftest import main as test
        return test()
    print("Foliomark internal worker. Launch Foliomark.exe for the application.", file=sys.stderr)
    return 2

if __name__ == "__main__":
    raise SystemExit(main())
