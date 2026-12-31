"""Everything that must pass before a commit. The parts don't depend on each other, so they run side by side.

    python _dev/test_all.py
"""
import subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PARTS = {
    "the plan and the numbers": ["node", "_dev/test_planner.js"],
    "phone and PC syncing": ["node", "--no-warnings", "_dev/test_sync.js", "--local"],
    "reminders": ["node", "_dev/test_reminders.mjs"],
    "the app in Chrome": [sys.executable, "_dev/test_app.py"],
}

def run(part):
    t = time.time()
    r = subprocess.run(PARTS[part], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return part, r.returncode, r.stdout + r.stderr, time.time() - t

def main():
    failed = []
    with ThreadPoolExecutor(len(PARTS)) as pool:
        for part, code, out, secs in pool.map(run, PARTS):
            print(f"{'FAIL' if code else 'ok  '} {part} ({secs:.1f}s)")
            if code:
                failed.append(part)
                print(out)
    print("FAILED: " + ", ".join(failed) if failed else "ALL TESTS PASS")
    return 1 if failed else 0

if __name__ == "__main__":
    sys.exit(main())
