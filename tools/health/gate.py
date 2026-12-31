"""The commit gate (git's pre-commit hook runs this): a save goes in only if

  1. it carries none of the files that must never be committed (`forbidden_in_commits` in health.config.json),
  2. the project's tests pass (`test_command`),
  3. no health count is worse than at the last save (health.py).

Then the new counts are recorded as the last save and the report card (HEALTH.txt) is written - both go into the same
commit. Git enforces this, not anyone's discipline: it runs whoever commits, in every session. Never bypass it
(`git commit --no-verify`); a count that must go up is the owner's decision (health.py --accept, with their yes).
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import health  # noqa: E402

for _s in (sys.stdout, sys.stderr):  # (a Windows console is cp1252: a failing test's ₱ or ✓ must not crash the report of it)
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass


def staged(root: Path) -> list[str]:
    r = subprocess.run(["git", "diff", "--cached", "--name-only"], cwd=root, capture_output=True, text=True)
    return [x for x in r.stdout.splitlines() if x.strip()]


def main() -> int:
    root = health.find_root()
    cfg = health.load_config(root)
    names = staged(root)
    bad = [n for n in names if n in cfg.get("forbidden_in_commits", []) or Path(n).name in cfg.get("forbidden_in_commits", [])]
    if bad:
        print("COMMIT REFUSED: these files are never committed: " + ", ".join(bad) + "  (git reset -q <file>)")
        return 1
    # (health first: it takes a second, and says exactly which count and which files)
    if not health.check(root, quiet=True):
        print("COMMIT REFUSED: a health count got worse.")
        return 1
    cmd = cfg.get("test_command")
    if cmd:
        print(f"gate: running the tests ({cmd}) ...")
        r = subprocess.run(cmd, cwd=root, shell=True, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode != 0:
            tail = [ln for ln in (r.stdout + r.stderr).splitlines() if ln.strip()][-25:]
            print("\n".join(tail))
            print("COMMIT REFUSED: the tests fail.")
            return 1
    done = health.save(root)
    subprocess.run(["git", "add", "--", health.STATE_DIR, health.REPORT_NAME], cwd=root)
    s = done["status"]
    acc = done.get("accepted", 0)
    print(f"gate: passed. Health: worse 0, same {s['same'] + s['new'] - acc}, better {s['better']}" + (f", HIGHER BY THE OWNER'S OK {acc}" if acc else "") + ".")
    return 0


if __name__ == "__main__":
    sys.exit(main())
