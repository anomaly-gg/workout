"""Project health: counts the signs of shortcut-taking in a codebase, and refuses to let them get worse.

The owner does not read code. Promises ("I'll follow the principles") decayed twice; what held was whatever the test
run enforced. So every principle is a COUNT here, with a RATCHET: the count at the last save is recorded, and a save
(commit) is refused when any count is higher. Debt that exists can't grow silently; it shrinks as files get touched.
The owner reads HEALTH.txt: plain words, three numbers (worse / same / better).

Generic: everything project-specific is in `health.config.json` at the project's root (see the kit's README).

    python tools/health/health.py            check: exit 1 and say what got worse (and where) when anything did
    python tools/health/health.py --report   write HEALTH.txt (now against the last save) and print it
    python tools/health/health.py --open     the same, and open it in Notepad
    python tools/health/health.py --save     the commit gate's: record now as the last save (only ever downward),
                                             add a line to the history, write HEALTH.txt
    python tools/health/health.py --accept "why"   ONLY WITH THE OWNER'S EXPLICIT YES: let today's higher counts
                                             stand; each one is listed on the report card with its reason, for good
    python tools/health/health.py --opened-if-changed   (post-commit) open HEALTH.txt when the last save changed a count
    python tools/health/health.py --redefine KEYS "why" [--start-ref REF]   a count's definition was changed in the
                                             config to measure what it says (KEYS: comma-separated): record it - from
                                             what to what, and the start re-measured at REF (the code as it was then,
                                             counted the new way) - listed on the report card for good

What is counted (lower is better; `counters` in the config add more):
    untested       source files no test ever loads, directly or through another file
    name_branches  comparisons against a name written in the code (x == "door") outside the data folders; with
                   `declared`, only the names of declared things (what the data folders declare); with `own`, not a
                   name the file itself writes (its own states and values)
    big_excess     lines beyond `size.big` in any one file, summed
    tangled        files that refer to more than `tangled_over` others
    over_limit     files over `size.limit` lines (must be 0)
A counter with `command` instead of `pattern` is counted by a program of the project's (for what lives outside the
code, such as data files): it prints "<count> <where>" lines.
"""
from __future__ import annotations

import datetime
import json
import shutil
import tempfile
import os
import re
import subprocess
import sys
import textwrap
from pathlib import Path

CONFIG_NAME = "health.config.json"
STATE_DIR = "health"
REPORT_NAME = "HEALTH.txt"

BUILT_IN = {
    "untested": ("Parts no test ever runs", "If one of these breaks, nothing notices until someone plays."),
    "name_branches": (
        "Places that single out one thing by its name",
        "Code that says \"if this is the door, do this\" instead of the door describing itself. Each is a spot to forget when something new is added.",
    ),
    "big_excess": ("Extra lines in oversized files", "Lines past {big} in any one file. A big file is one file doing several jobs."),
    "tangled": ("Parts that lean on more than {tangled_over} others", "A change in any of those others can break them."),
    "over_limit": ("Files over the hard size limit ({limit} lines)", "Must stay 0."),
}
# (and "__main__": Python's `if __name__ == "__main__":` only says "when run, not when a test loads it", 2026-12-20)
IGNORED_NAMES = {"string", "number", "table", "boolean", "function", "nil", "userdata", "thread", "object", "undefined", "Instance", "CFrame", "Vector3", "Vector2", "Color3", "__main__"}


def find_root(start: Path | None = None) -> Path:
    p = (start or Path.cwd()).resolve()
    for d in [p, *p.parents]:
        if (d / CONFIG_NAME).exists():
            return d
    raise SystemExit(f"no {CONFIG_NAME} here or above: this project has no health gate yet (see the health-kit README)")


def load_config(root: Path) -> dict:
    cfg = json.loads((root / CONFIG_NAME).read_text(encoding="utf-8"))
    cfg.setdefault("source", ["src"])
    cfg.setdefault("tests", ["tests"])
    cfg.setdefault("extensions", [".luau"])
    cfg.setdefault("import_line", r"require\(")
    cfg.setdefault("comment", "--")
    cfg.setdefault("size", {})
    cfg["size"].setdefault("limit", 500)
    cfg["size"].setdefault("big", 400)
    cfg["size"].setdefault("near", 480)
    cfg.setdefault("tangled_over", 20)
    cfg.setdefault("name_branches", {})
    cfg["name_branches"].setdefault("exclude", [])
    cfg["name_branches"].setdefault("own", False)
    cfg.setdefault("counters", [])
    return cfg


def _git_files(root: Path) -> set[Path] | None:
    """The files git keeps here (tracked + new, minus what .gitignore leaves out), or None outside a git repo.
    So build output, copies and caches that git ignores are never counted as the project's parts."""
    try:
        r = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=root, capture_output=True)
    except OSError:
        return None
    if r.returncode != 0:
        return None
    return {(root / x).resolve() for x in r.stdout.decode("utf-8", "replace").split("\0") if x}


def _files(root: Path, dirs: list[str], exts: list[str]) -> list[Path]:
    kept = _git_files(root)
    out = []
    for d in dirs:
        base = root / d
        if base.is_file():  # (a single file can be listed too: a project's main file at its root)
            out += [base] if base.suffix in exts and (kept is None or base.resolve() in kept) else []
        elif base.exists():
            out += [f for f in sorted(base.rglob("*")) if f.is_file() and f.suffix in exts and (kept is None or f.resolve() in kept)]
    return out


def _rel(root: Path, f: Path) -> str:
    return f.relative_to(root).as_posix()


def _code_lines(text: str, comment: str) -> list[str]:
    """The lines with their comments taken off (a line that starts with the comment mark, and a trailing ` mark ...`)."""
    out = []
    block = False
    for ln in text.split("\n"):
        s = ln.strip()
        if comment == "--":  # (Lua's block comments)
            if block:
                if "]]" in s:
                    block = False
                continue
            if s.startswith("--[["):
                block = "]]" not in s
                continue
        if s.startswith(comment):
            continue
        cut = ln.find(" " + comment + " ")
        out.append(ln[:cut] if cut >= 0 else ln)
    return out


def _declared_names(root: Path, spec: dict | None, comment: str, exts: list[str]) -> set[str] | None:
    """The names the data declares (name_branches.declared: `in` - files or folders - and `patterns`, each with one
    group: the name), or None (no `declared`: every name counts)."""
    if not spec:
        return None
    pats = [re.compile(x) for x in spec.get("patterns", [])]
    out: set[str] = set()
    for place in spec.get("in", []):
        base = root / place
        files = [base] if base.is_file() else [f for f in sorted(base.rglob("*")) if f.is_file() and f.suffix in exts]
        for f in files:
            for ln in _code_lines(f.read_text(encoding="utf-8", errors="replace"), comment):
                for pat in pats:
                    out.update(pat.findall(ln))
    return out


def measure(root: Path, cfg: dict) -> tuple[dict, dict, list[str]]:
    """-> (counts, detail: {key: {file: n}}, warnings)."""
    src = _files(root, cfg["source"], cfg["extensions"])
    tests = _files(root, cfg["tests"], cfg["extensions"])
    text = {f: f.read_text(encoding="utf-8", errors="replace") for f in src}
    nlines = {f: len(t.splitlines()) for f, t in text.items()}
    counts: dict[str, int] = {}
    detail: dict[str, dict[str, int]] = {}
    size = cfg["size"]

    # sizes
    over = {f: n for f, n in nlines.items() if n > size["limit"]}
    counts["over_limit"] = len(over)
    detail["over_limit"] = {_rel(root, f): n for f, n in over.items()}
    big = {f: n - size["big"] for f, n in nlines.items() if n > size["big"]}
    counts["big_excess"] = sum(big.values())
    detail["big_excess"] = {_rel(root, f): n for f, n in big.items()}

    # who refers to whom: a file's name on one of another file's import lines
    by_stem: dict[str, list[Path]] = {}
    for f in src:
        by_stem.setdefault(f.stem, []).append(f)
    # (`import_line` is one regex, or one per file extension - {".java": ..., ".js": ...} - for a project in two
    # languages that refer to each other differently: Java names a class on any code line, JS only on an import line)
    # A key may name several extensions - ".js .mjs" - and then those files refer only to each other: a Java line
    # with the word `index` on it is not a reference to index.js)
    il = cfg["import_line"]
    imps: dict[str, tuple[re.Pattern, set[str]]] = {}
    if isinstance(il, dict):
        for key, x in il.items():
            group = set(key.split())
            for e in group:
                imps[e] = (re.compile(x), group)
    imp_one = None if imps else re.compile(il)

    def imp_for(ext: str):
        return imps.get(ext, (None, set()))[0] if imps else imp_one

    def reaches(ext: str, target: Path) -> bool:
        return not imps or target.suffix in imps.get(ext, (None, set()))[1]
    # (a word joined to a hyphen is part of a hyphenated name - "site" in ./plan-site.js - not a reference to site.js)
    word = re.compile(r"(?<![\w-])[A-Za-z_][A-Za-z0-9_]*(?![\w-])")
    # (a file name with a hyphen or a dot in it - portal-wall.js - is never one word: look for it whole)
    odd = [(st, re.compile(r"(?<![\w.-])" + re.escape(st) + r"(?![\w-])")) for st in by_stem if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", st)]

    # (a manifest - `manifests` in the config: a file that LISTS modules for something else to load, e.g. a boot order
    # the main script requires in a loop - refers to every module it names, on any line)
    manifests = {(root / m).resolve() for m in cfg.get("manifests", [])}

    def refs(f: Path | None, body: str, ext: str = "", as_listed: bool = True) -> set[Path]:
        out: set[Path] = set()
        listing = as_listed and f is not None and f.resolve() in manifests
        ext = f.suffix if f is not None else ext
        imp = imp_for(ext)
        for ln in _code_lines(body, cfg["comment"]) if listing else body.split("\n"):
            if not listing and (imp is None or not imp.search(ln)):
                continue
            words = word.findall(ln)
            for w in words + [st for st, pat in odd if pat.search(ln)]:
                found = by_stem.get(w)
                if not found:
                    continue
                if len(found) > 1:  # (two files of one name: the one the line's path leads to, the one whose folder the line names, or its neighbour)
                    paths = re.findall(r"[\w./-]*(?<![\w-])" + re.escape(w) + r"\.\w+", ln) if f is not None else []
                    # (Godot's res://crowd/x.gd is seen here as //crowd/x.gd: Windows would look for a computer called crowd)
                    exact = [c for c in found if any((f.parent / m.lstrip("/")).resolve() == c.resolve() for m in paths)]
                    named = [c for c in found if c.parent.name in words]
                    near = [c for c in found if f is not None and c.parent == f.parent]
                    # (a file's own parts live in the folder of its name - Rust's sim/state.rs and sim/state/clock.rs -
                    # so its `mod clock` is that one, not sim/systems/clock.rs)
                    own = [c for c in found if f is not None and c.parent == f.parent / f.stem]
                    found = exact or named or own or near or found
                out.update(c for c in found if c != f and reaches(ext, c))
        return out

    graph = {f: refs(f, t) for f, t in text.items()}
    # (a manifest is a list, not a part that leans on what it lists)
    tangled = {f: len(o) for f, o in graph.items() if len(o) > cfg["tangled_over"] and f.resolve() not in manifests}
    counts["tangled"] = len(tangled)
    detail["tangled"] = {_rel(root, f): n for f, n in tangled.items()}

    # what the tests load
    seen: set[Path] = set()
    stack: list[Path] = []
    eps = [(re.compile(e["test_line"]), [(root / x).resolve() for x in e["loads"]]) for e in cfg.get("entry_points", [])]
    by_path = {f.resolve(): f for f in src}
    for t in tests:
        body = t.read_text(encoding="utf-8", errors="replace")
        stack += list(refs(None, body, t.suffix))
        # (`entry_points`: a test that opens a page in a browser, or runs the server, loads that page / the server's
        # main file - and through it everything it lists. A web page has no import line a test could name.)
        for pat, loads in eps:
            if pat.search(body):
                stack += [by_path[x] for x in loads if x in by_path]
    # (`one_part`: a regex whose group names the part a file belongs to - C#'s `partial class X` split over several
    # files: running one of them runs them all)
    joined: dict[Path, list[Path]] = {}
    if cfg.get("one_part"):
        jp = re.compile(cfg["one_part"])
        parts: dict[str, list[Path]] = {}
        for f, t in text.items():
            for name in set(jp.findall("\n".join(_code_lines(t, cfg["comment"])))):
                parts.setdefault(name, []).append(f)
        for members in parts.values():
            for f in members:
                joined.setdefault(f, []).extend(m for m in members if m != f)
    while stack:
        f = stack.pop()
        if f not in seen:
            seen.add(f)
            stack += list(graph[f]) + joined.get(f, [])
    skip = [s for s in cfg.get("untested_exclude", [])]
    untested = [f for f in src if f not in seen and not any(_rel(root, f).startswith(s) for s in skip)]
    counts["untested"] = len(untested)
    detail["untested"] = {_rel(root, f): 1 for f in untested}

    # names written into the code
    cmp_pat = re.compile(r"""([A-Za-z_][A-Za-z0-9_.]*(?:\[[^\]]*\])?)\s*(?:==|~=|!=)=?\s*["']([A-Za-z_][A-Za-z0-9_ ]*)["']""")
    lit_pat = re.compile(r"""["']([A-Za-z_][A-Za-z0-9_ ]*)["']""")
    nbc = cfg["name_branches"]
    excl = nbc["exclude"]
    declared = _declared_names(root, nbc.get("declared"), cfg["comment"], cfg["extensions"])
    nb: dict[str, int] = {}
    # (`own`: the names a file writes itself - outside a comparison - are its own states and values, not someone
    # else's thing singled out. `own_with_page`: a web page (.html) and the scripts and styles it loads on its import
    # lines run as one program in one scope, so they share their own names: splitting a page into files doesn't make
    # its menu names someone else's. Only what the page loads, never everything a manifest names (2026-12-10, the
    # cash-in station))
    own_of = {f: set(lit_pat.findall("\n".join(cmp_pat.sub(" ", ln) for ln in _code_lines(t, cfg["comment"])))) if nbc["own"] else set()
              for f, t in text.items()}
    if nbc["own"] and nbc.get("own_with_page"):
        for m in [f for f in text if f.suffix == ".html"]:
            page = [m, *refs(m, text[m], as_listed=False)]
            pooled = set().union(*(own_of.get(g, set()) for g in page))
            for g in page:
                if g in own_of:
                    own_of[g] = own_of[g] | pooled
    for f, t in text.items():
        r = _rel(root, f)
        if any(r.startswith(e) for e in excl):
            continue
        lines = _code_lines(t, cfg["comment"])
        own = own_of[f]
        n = 0
        for ln in lines:
            for left, right in cmp_pat.findall(ln):
                if right in IGNORED_NAMES or left.startswith("type"):
                    continue
                if declared is not None and right not in declared:
                    continue
                if right in own:
                    continue
                n += 1
        if n:
            nb[r] = n
    counts["name_branches"] = sum(nb.values())
    detail["name_branches"] = nb

    # the project's own counters
    for c in cfg["counters"]:
        if c.get("command"):
            # (`command`: what is counted lives outside the code - data files, say - so a small program of the
            # project's counts it and prints one line per place: "<count> <where>"; the sum is the count)
            counts[c["key"]], detail[c["key"]] = _command_count(root, c)
            continue
        pat = re.compile(c["pattern"])
        # (`own_names`: {pattern, in} - a match whose name (the counter pattern's group) is written only in `in` - by
        # `pattern` - and nowhere else is the code's own note, not what the counter is about)
        mine: set[str] = set()
        if c.get("own_names"):
            wpat = re.compile(c["own_names"]["pattern"])
            inside, outside = set(), set()
            for f, t in text.items():
                found = set(wpat.findall("\n".join(_code_lines(t, cfg["comment"]))))
                (inside if any(_rel(root, f).startswith(p) for p in c["own_names"]["in"]) else outside).update(found)
            mine = inside - outside
        d: dict[str, int] = {}
        for f, t in text.items():
            r = _rel(root, f)
            if c.get("in") and not any(r.startswith(p) for p in c["in"]):
                continue
            if f.name in c.get("except", []) or any(r.startswith(p) for p in c.get("except_in", [])):
                continue
            n = sum(sum(1 for x in pat.findall(ln) if not (mine and isinstance(x, str) and x in mine)) for ln in _code_lines(t, cfg["comment"]))
            if n:
                d[r] = n
        counts[c["key"]] = sum(d.values())
        detail[c["key"]] = d

    warnings = []
    near = sorted((n, _rel(root, f)) for f, n in nlines.items() if size["near"] <= n <= size["limit"])
    if near:
        at = [r for n, r in near if n == size["limit"]]
        warnings.append(f"{len(near)} files are within {size['limit'] - size['near']} lines of the size limit ({size['limit']})" + (f"; {len(at)} sit exactly on it: " + ", ".join(Path(r).stem for r in at) if at else "") + ".")
    return counts, detail, warnings


def _command_count(root: Path, c: dict) -> tuple[int, dict[str, int]]:
    """A counter measured by the project's own program: each output line "<n> <where>" adds n at <where>. A program
    that fails can't vouch for anything, so it counts as one problem at "(the counting program failed)"."""
    r = subprocess.run(c["command"], cwd=root, shell=True, capture_output=True, text=True)
    d: dict[str, int] = {}
    if r.returncode != 0:
        return 1, {"(the counting program failed)": 1}
    for ln in r.stdout.splitlines():
        parts = ln.strip().split(None, 1)
        if parts and parts[0].isdigit() and int(parts[0]):
            where = parts[1] if len(parts) > 1 else "(everywhere)"
            d[where] = d.get(where, 0) + int(parts[0])
    return sum(d.values()), d


def _state_path(root: Path, name: str) -> Path:
    return root / STATE_DIR / name


def load_state(root: Path) -> dict:
    p = _state_path(root, "baseline.json")
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def _write_json(p: Path, data) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def limits(cfg: dict) -> dict[str, int]:
    """Counts with a fixed ceiling (whatever the last save was)."""
    out = {"over_limit": 0}
    for c in cfg["counters"]:
        if "max" in c:
            out[c["key"]] = c["max"]
    return out


def compare(counts: dict, state: dict, cfg: dict, detail: dict | None = None, old_detail: dict | None = None) -> dict[str, str]:
    """-> {key: 'worse' | 'same' | 'better' | 'new'} against the last save (and any fixed ceiling)."""
    base = state.get("baseline", {})
    cap = limits(cfg)
    # (owner, 2026-12-10: a project that STARTED with files over the hard size limit - it existed long before the gate -
    # records them as start debt: the count only ever goes down, and no file may newly go over (explain_worse names it).
    # A project that started at 0 keeps the fixed ceiling. The first save records the start as it is.)
    start = state.get("start", {}).get("counts")
    debt_mode = start is None or start.get("over_limit", 0) > 0
    if debt_mode:
        cap.pop("over_limit", None)
    out = {}
    for k, v in counts.items():
        if k in cap and v > cap[k]:
            out[k] = "worse"
        elif k not in base:
            out[k] = "new"
        elif v > base[k]:
            out[k] = "worse"
        elif v < base[k]:
            out[k] = "better"
        else:
            out[k] = "same"
    if debt_mode and start is not None and detail is not None and old_detail is not None:
        if set(detail.get("over_limit", {})) - set(old_detail.get("over_limit", {})):
            out["over_limit"] = "worse"
    return out


def labels(cfg: dict) -> dict[str, tuple[str, str]]:
    fmt = {"big": cfg["size"]["big"], "limit": cfg["size"]["limit"], "tangled_over": cfg["tangled_over"]}
    out = {k: (a.format(**fmt), b.format(**fmt)) for k, (a, b) in BUILT_IN.items()}
    for c in cfg["counters"]:
        out[c["key"]] = (c.get("label", c["key"]), c.get("meaning", ""))
    for k, v in cfg.get("labels", {}).items():
        out[k] = (v.get("label", out.get(k, (k, ""))[0]), v.get("meaning", out.get(k, (k, ""))[1]))
    return out


ORDER = ["untested", "name_branches"]


def _keys(counts: dict, cfg: dict) -> list[str]:
    mine = [c["key"] for c in cfg["counters"]]
    return [k for k in ORDER + mine + ["big_excess", "tangled", "over_limit"] if k in counts]


def _history(root: Path) -> list[dict]:
    hist = _state_path(root, "history.jsonl")
    return [json.loads(x) for x in hist.read_text(encoding="utf-8").splitlines() if x.strip()] if hist.exists() else []


def accepted_since_last_save(root: Path, state: dict) -> list[dict]:
    rows = _history(root)
    since = rows[-1]["date"] if rows else ""
    return [a for a in state.get("accepted", []) if a["date"] > since]


def report_text(root: Path, cfg: dict, counts: dict, status: dict, state: dict, warnings: list[str], against: dict | None = None, accepted_now: list[dict] | None = None) -> str:
    """The report card, plain text for Notepad. `against`: the counts to show as "last save" (default: the baseline);
    `accepted_now`: increases the owner accepted since the last save - said at the top, never only in the list."""
    lab = labels(cfg)
    accepted_now = accepted_now or []
    base = dict(against if against is not None else state.get("baseline", {}))
    for a in accepted_now:  # (what it really was at the last save, not the raised bar)
        if a.get("from") is not None:
            base[a["key"]] = min(base.get(a["key"], a["from"]), a["from"])
    higher = {a["key"] for a in accepted_now}
    start = state.get("start", {})
    sc = start.get("counts", {})
    n = {s: sum(1 for v in status.values() if v == s) for s in ("worse", "same", "better", "new")}
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    title = f"{cfg.get('name', root.name).upper()} - HEALTH"
    L = [f"{title}{' ' * max(2, 72 - len(title) - len(now))}{now}", ""]
    L.append(f"  Since the last save:   Worse {n['worse']}     Same {n['same'] + n['new'] - len(higher - {k for k, v in status.items() if v == 'worse'})}     Better {n['better']}")
    L.append('  "Worse" must stay 0: a save (commit) is refused when it isn\'t.')
    if higher:
        L.append(f"  HIGHER BY YOUR OK: {len(higher)}  (a count you let go up - listed below)")
    L.append("")
    sd = start.get("date", "")[5:10] if start else ""
    L.append(f"  {'':46s}{'start':>7s}{'last':>8s}")
    L.append(f"  {'WHAT IS COUNTED (lower is better)':46s}{sd:>7s}{'save':>8s}{'now':>8s}")
    L.append("  " + "-" * 76)
    for k in _keys(counts, cfg):
        s = status[k]
        mark = "HIGHER (your OK)" if k in higher and s != "worse" else {"worse": "WORSE", "better": "better", "same": "same", "new": "(first count)"}[s]
        L.append(f"  {lab[k][0][:45]:46s}{str(sc.get(k, '-')):>7s}{str(base.get(k, '-')):>8s}{counts[k]:>8d}   {mark}")
    L.append("")
    L.append("  WARNINGS")
    for w in warnings:
        L += textwrap.wrap(w, 74, initial_indent="  - ", subsequent_indent="    ")
    if not warnings:
        L.append("  (none)")
    L.append("")
    L.append("  INCREASES YOU ACCEPTED (each one needed your yes)")
    acc = state.get("accepted", [])
    for a in acc[-12:]:
        L += textwrap.wrap(f"{a['date'][:10]}  {lab.get(a['key'], (a['key'], ''))[0]}: {a['from']} -> {a['to']}. Why: {a['reason']}", 74, initial_indent="  - ", subsequent_indent="    ")
    if not acc:
        L.append("  (none)")
    L.append("")
    red = state.get("redefined", [])
    if red:
        L.append("  COUNTS MADE TO MEASURE WHAT THEY SAY (each one listed here for good)")
        for x in red[-12:]:
            L += textwrap.wrap(f"{x['date'][:10]}  {lab.get(x['key'], (x['key'], ''))[0]}: counted the new way, {x['from']} -> {x['to']} (at the start: {x['start_from']} -> {x['start_to']}). Why: {x['reason']}", 74, initial_indent="  - ", subsequent_indent="    ")
        L.append("")
    L.append("  LAST SAVES")
    rows = _history(root)
    for r in rows[-8:]:
        L.append(f"  {r['date'][:16].replace('T', ' ')}   worse {r['worse']}   same {r['same']}   better {r['better']}" + (f"   higher by your OK {r['accepted']}" if r.get("accepted") else "") + (f"   ({r['note']})" if r.get("note") else ""))
    if not rows:
        L.append("  (none yet)")
    L.append("")
    L.append("  WHAT THE LINES MEAN")
    for k in _keys(counts, cfg):
        if lab[k][1]:
            L.append(f"  {lab[k][0]}:")
            L += textwrap.wrap(lab[k][1], 70, initial_indent="      ", subsequent_indent="      ")
    L.append("")
    return "\n".join(L)


def explain_worse(counts: dict, detail: dict, status: dict, state: dict, cfg: dict, old_detail: dict) -> list[str]:
    lab = labels(cfg)
    base = state.get("baseline", {})
    cap = limits(cfg)
    out = []
    for k, s in status.items():
        if s != "worse":
            continue
        was = base.get(k, cap.get(k, 0))
        out.append(f"WORSE: {lab[k][0]}: {was} -> {counts[k]}")
        od = old_detail.get(k, {})
        ups = sorted(((n - od.get(f, 0), f) for f, n in detail.get(k, {}).items() if n > od.get(f, 0)), reverse=True)
        for d, f in ups[:12]:
            out.append(f"    +{d}  {f}")
    return out


def gate_problem(root: Path) -> str | None:
    """Why the commit gate isn't switched on here, or None. (The gate is git's pre-commit hook; `core.hooksPath` is a
    local setting, so a fresh clone - or anyone who changed it - has no gate until it's set again.)"""
    if not (root / ".git").exists():
        return None  # (not a git checkout: nothing to gate)
    hook = root / "tools" / "hooks" / "pre-commit"
    if not hook.exists():
        return "the commit gate's hook is missing (tools/hooks/pre-commit)"
    r = subprocess.run(["git", "config", "core.hooksPath"], cwd=root, capture_output=True, text=True)
    if r.stdout.strip().replace("\\", "/").rstrip("/") != "tools/hooks":
        return "the commit gate is switched off here: run  git config core.hooksPath tools/hooks"
    return None


def check(root: Path | None = None, quiet: bool = False) -> bool:
    """True when nothing got worse than the last save (and the commit gate is switched on). Prints what did, and in
    which files."""
    root = root or find_root()
    cfg = load_config(root)
    counts, detail, _ = measure(root, cfg)
    state = load_state(root)
    dp = _state_path(root, "detail.json")
    old_detail = json.loads(dp.read_text(encoding="utf-8")) if dp.exists() else {}
    status = compare(counts, state, cfg, detail, old_detail)
    lines = explain_worse(counts, detail, status, state, cfg, old_detail)
    off = gate_problem(root)
    if off:
        lines.append("GATE OFF: " + off)
    for ln in lines:
        print(ln)
    if lines:
        print("HEALTH GOT WORSE: undo that, or do it the proper way. (Letting a count stand higher is the owner's call: --accept, only with their yes.)")
    elif not quiet:
        better = [k for k, s in status.items() if s == "better"]
        print("health: nothing worse" + (f"; better: {', '.join(better)}" if better else ""))
    return not lines


def save(root: Path, note: str = "") -> dict:
    """Record now as the last save: counts only ever move down here (a worse one is refused before this runs)."""
    cfg = load_config(root)
    counts, detail, warnings = measure(root, cfg)
    state = load_state(root)
    dp = _state_path(root, "detail.json")
    status = compare(counts, state, cfg, detail, json.loads(dp.read_text(encoding="utf-8")) if dp.exists() else {})
    if any(s == "worse" for s in status.values()):
        raise SystemExit("health: a count is worse - not saved")
    before = dict(state.get("baseline", {}))
    accepted_now = accepted_since_last_save(root, state)
    stamp = datetime.datetime.now().isoformat(timespec="microseconds")
    if "start" not in state:
        state["start"] = {"date": stamp, "counts": dict(counts)}
    for k, v in counts.items():
        state["start"]["counts"].setdefault(k, v)
    state["baseline"] = dict(counts)
    state.setdefault("accepted", [])
    n = {s: sum(1 for v in status.values() if v == s) for s in ("worse", "same", "better", "new")}
    row = {"date": stamp, "worse": 0, "same": n["same"] + n["new"] - len({a["key"] for a in accepted_now}), "better": n["better"], "counts": counts}
    if accepted_now:
        row["accepted"] = len({a["key"] for a in accepted_now})
    if note:
        row["note"] = note
    hist = _state_path(root, "history.jsonl")
    hist.parent.mkdir(parents=True, exist_ok=True)
    _write_json(_state_path(root, "baseline.json"), state)
    _write_json(_state_path(root, "detail.json"), detail)
    with hist.open("a", encoding="utf-8", newline="\n") as fh:  # (first: the card's LAST SAVES lists this one)
        fh.write(json.dumps(row, sort_keys=True) + "\n")
    (root / REPORT_NAME).write_text(report_text(root, cfg, counts, status, state, warnings, against=before or counts, accepted_now=accepted_now), encoding="utf-8", newline="\n")
    return {"status": n, "counts": counts, "accepted": len({a["key"] for a in accepted_now})}


def accept(root: Path, reason: str) -> None:
    cfg = load_config(root)
    counts, detail, warnings = measure(root, cfg)
    state = load_state(root)
    dp = _state_path(root, "detail.json")
    status = compare(counts, state, cfg, detail, json.loads(dp.read_text(encoding="utf-8")) if dp.exists() else {})
    cap = limits(cfg)
    stamp = datetime.datetime.now().isoformat(timespec="microseconds")
    state.setdefault("accepted", [])
    took = 0
    for k, s in status.items():
        if s == "worse":
            if k in cap and counts[k] > cap[k]:
                raise SystemExit(f"health: {k} has a fixed ceiling ({cap[k]}): that one can't be accepted, only fixed")
            if k == "over_limit":  # (start debt: a file newly over the hard limit is never accepted, only split)
                raise SystemExit("health: a file went over the hard size limit: that can't be accepted, only fixed")
            state.setdefault("baseline", {})
            state["accepted"].append({"date": stamp, "key": k, "from": state["baseline"].get(k), "to": counts[k], "reason": reason})
            state["baseline"][k] = counts[k]
            took += 1
    if not took:
        print("health: nothing is worse - nothing to accept")
        return
    _write_json(_state_path(root, "baseline.json"), state)
    _write_json(_state_path(root, "detail.json"), detail)
    print(f"health: {took} higher count(s) accepted ({reason}) - listed on the report card")


def redefine(root: Path, keys: list[str], reason: str, start_ref: str | None = None) -> None:
    """A count's definition changed in the config (to measure what it says): record from what to what, now and at the
    start (`start_ref`: the code as it was at the start, measured the new way), and take the new numbers as the bar."""
    cfg = load_config(root)
    counts, detail, _ = measure(root, cfg)
    state = load_state(root)
    for k in keys:
        if k not in counts:
            raise SystemExit(f"health: no count called {k}")
    start_counts = counts
    if start_ref:
        tmp = Path(tempfile.mkdtemp(prefix="health_start_"))
        try:
            r = subprocess.run(["git", "worktree", "add", "--detach", str(tmp / "tree"), start_ref], cwd=root, capture_output=True, text=True)
            if r.returncode != 0:
                raise SystemExit("health: couldn't check out " + start_ref + ": " + r.stderr.strip())
            start_counts, _, _ = measure(tmp / "tree", cfg)
        finally:
            subprocess.run(["git", "worktree", "remove", "--force", str(tmp / "tree")], cwd=root, capture_output=True, text=True)
            shutil.rmtree(tmp, ignore_errors=True)
    stamp = datetime.datetime.now().isoformat(timespec="microseconds")
    state.setdefault("baseline", {})
    state.setdefault("start", {"date": stamp, "counts": {}})
    state.setdefault("redefined", [])
    for k in keys:
        state["redefined"].append({"date": stamp, "key": k, "from": state["baseline"].get(k), "to": counts[k], "start_from": state["start"]["counts"].get(k), "start_to": start_counts[k], "reason": reason})
        state["baseline"][k] = counts[k]
        state["start"]["counts"][k] = start_counts[k]
    _write_json(_state_path(root, "baseline.json"), state)
    _write_json(_state_path(root, "detail.json"), detail)
    print(f"health: {', '.join(keys)} counted the new way - listed on the report card")


def write_report(root: Path) -> str:
    cfg = load_config(root)
    counts, _, warnings = measure(root, cfg)
    state = load_state(root)
    text = report_text(root, cfg, counts, compare(counts, state, cfg), state, warnings, accepted_now=accepted_since_last_save(root, state))
    (root / REPORT_NAME).write_text(text, encoding="utf-8", newline="\n")
    return text


def open_report(root: Path) -> None:
    p = root / REPORT_NAME
    if not p.exists():
        return
    if os.name == "nt":
        subprocess.Popen(["notepad.exe", str(p)])
    else:
        print(p.read_text(encoding="utf-8"))


def changed_at_last_save(root: Path) -> bool:
    rows = _history(root)
    if len(rows) <= 1:
        return True  # (the first save: show the card)
    last = rows[-1]
    return last.get("better", 0) > 0 or last.get("accepted", 0) > 0 or last["counts"] != rows[-2]["counts"]


def main(argv: list[str]) -> int:
    root = find_root()
    if "--save" in argv:
        r = save(root, note=argv[argv.index("--save") + 1] if len(argv) > argv.index("--save") + 1 and not argv[argv.index("--save") + 1].startswith("--") else "")
        print(f"health saved: worse 0, same {r['status']['same'] + r['status']['new']}, better {r['status']['better']}")
        return 0
    if "--accept" in argv:
        i = argv.index("--accept")
        if len(argv) <= i + 1 or not argv[i + 1].strip():
            raise SystemExit('health: --accept needs the reason, in the owner\'s words: --accept "why"')
        accept(root, argv[i + 1])
        return 0
    if "--redefine" in argv:
        i = argv.index("--redefine")
        if len(argv) <= i + 2 or not argv[i + 2].strip():
            raise SystemExit('health: --redefine KEYS "why" [--start-ref REF]')
        ref = argv[argv.index("--start-ref") + 1] if "--start-ref" in argv else None
        redefine(root, [k.strip() for k in argv[i + 1].split(",") if k.strip()], argv[i + 2], ref)
        return 0
    if "--opened-if-changed" in argv:
        if load_config(root).get("open_report", True) and changed_at_last_save(root):
            open_report(root)
        return 0
    if "--report" in argv or "--open" in argv:
        print(write_report(root))
        if "--open" in argv:
            open_report(root)
        return 0
    return 0 if check(root) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
