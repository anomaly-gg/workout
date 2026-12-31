"""The app used the way a person uses it, in Chrome. Scenarios are independent and run side by side, a few at a time.

    python _dev/test_app.py [words in a scenario's name]
"""
import sys, time, traceback
from concurrent.futures import ThreadPoolExecutor
from app_page import app

def saved(page, key):
    return page.evaluate("k => JSON.parse(localStorage.getItem('wo_' + k + '_v2'))", key)

def test_every_screen_opens(a):
    with a.open() as p:
        for name in ("skills", "progress", "history", "home"):
            p.click(f"#nav [data-screen={name}]")
            assert p.locator(f"#{name}").is_visible(), name
        p.click("#sciBtn"); assert p.locator("#sheet").is_visible()

def test_a_workout_is_logged(a):
    with a.open() as p:
        p.click("#startBtn")
        p.click(".set.active [data-check]")
        p.click("#rSkip")
        p.click("#sFinishTop"); p.click('#sheet [data-a="yes"]')
        assert p.locator("#finish").is_visible()
        p.click("#fDone")
        h = saved(p, "history")
        assert len(h) == 1 and len(h[0]["entries"]) == 1 and len(h[0]["entries"][0]["sets"]) == 1, h

def test_short_workout_has_every_move_with_fewer_sets(a):
    with a.open() as p:
        p.click("#shortBtn")
        s = saved(p, "session")
        assert s["short"] and len(s["entries"]) == 7 and all(len(e["sets"]) == 2 for e in s["entries"]), s
        p.click(".set.active [data-check]"); p.click("#rSkip")
        p.click("#sFinishTop"); p.click('#sheet [data-a="yes"]')
        h = saved(p, "history")[0]
        assert h["short"] and h["entries"][0]["planned"] == 2, h

def test_side_plank_times_both_sides_and_logs_the_shorter(a):
    with a.open() as p:
        p.clock.install()
        p.click("#startBtn"); p.click('[data-seg="1"]')
        assert "per side" in p.inner_text(".s-chips").lower()
        p.click(".set.active [data-hold]")
        assert p.inner_text("#hSide").lower() == "left side"
        p.clock.run_for(3000 + 20_000); p.click("#hStop")
        assert p.inner_text("#hSide").lower() == "right side"
        p.clock.run_for(2000); p.click("#hStop")          # ready early: starts the second side, keeps the first
        assert p.locator("#hold").is_visible()
        p.clock.run_for(16_000); p.click("#hStop")
        first = saved(p, "session")["entries"][1]["sets"][0]
        assert first["done"] and first["r"] == "16", first

def test_stretch_pauses_and_skips(a):
    with a.open() as p:
        p.clock.install()
        p.click("#home [data-stretch]")
        steps = p.evaluate("stretchSteps()")
        p.clock.run_for(5000 + 10_000); p.click("#stPause")
        before = p.inner_text("#stTime"); p.clock.run_for(20_000)
        assert p.inner_text("#stTime") == before, "paused, but the time moved"
        p.click("#stPause")
        for s in steps:
            assert p.inner_text(".st-name").lower() == s["name"].lower(), s
            p.click("#stSkip")
        p.click("#stClose")
        assert p.locator("#home").is_visible() and p.locator("#stretch").is_hidden()

def test_stretch_runs_by_itself_from_home(a):
    with a.open() as p:
        p.clock.install()
        p.click("#home [data-stretch]")
        steps = p.evaluate("stretchSteps()")
        for s in steps:                                  # only time passes: get ready, then hold
            assert p.inner_text(".st-name").lower() == s["name"].lower(), s
            p.clock.fast_forward(5300); assert p.inner_text("#stLbl").lower() == "breathe"
            p.clock.fast_forward(s["secs"] * 1000 + 300)
        assert p.locator(".st-done").is_visible(), "the whole routine should finish without a tap"
        assert not saved(p, "history"), "a stretch is not a workout"

def test_stretch_is_offered_after_stopping_early_and_back_returns(a):
    with a.open() as p:
        p.click("#startBtn"); p.click(".set.active [data-check]"); p.click("#rSkip")
        p.click("#sFinishTop"); p.click('#sheet [data-a="yes"]')
        p.click("#finish [data-stretch]")
        assert p.locator("#stretch").is_visible()
        p.go_back(); p.wait_for_selector("#stretch", state="hidden")
        assert p.locator("#finish").is_visible()

def test_an_update_waits_until_nothing_is_open(a):
    with a.open() as p:
        p.clock.install()
        p.evaluate("sent = null; updateFound = () => { sent = null; waitingWorker = { postMessage: m => { sent = m; } }; applyUpdate(); }")
        def held_until(close):
            p.evaluate("updateFound()"); p.clock.run_for(5000)
            assert p.evaluate("sent") is None, "the update interrupted: " + close
            p.click(close); p.clock.run_for(2500)
        p.click("#home [data-stretch]"); held_until("#stClose")
        assert p.evaluate("sent") == "skipWaiting"
        p.click("#svOnboard"); p.evaluate("updateFound()"); p.clock.run_for(5000)
        assert p.evaluate("sent") is None, "the update interrupted the survey"
        p.evaluate("closeSurvey()"); p.clock.run_for(2500)
        assert p.evaluate("sent") == "skipWaiting"
        p.click("#startBtn"); p.click(".set.active [data-check]"); p.click("#rSkip")
        p.evaluate("updateFound()"); p.click("#sFinishTop"); p.click('#sheet [data-a="yes"]'); p.clock.run_for(5000)
        assert p.locator("#finish").is_visible() and p.evaluate("sent") is None, "the update interrupted the finish screen"
        p.click("#fDone"); p.clock.run_for(2500)
        assert p.evaluate("sent") == "skipWaiting"

def test_workout_paused_before_the_plank_left_still_opens(a):
    plank = {"key": "plank", "level": 1, "name": "Plank", "type": "timed", "sets": [{"r": "30", "done": False}]}
    done = {"workout": "A", "started": 1767000000000, "ended": 1767000100000, "entries": [{**plank, "sets": [{"r": "40", "done": True}]}]}
    with a.open(session={"workout": "A", "started": 1767000000000, "idx": 0, "entries": [plank]}, history=[done], levels={"plank": 1}) as p:
        assert p.inner_text(".s-title").lower() == "plank"
        p.click(".set.active [data-check]"); p.click("#sFinish"); p.click("#fDone")
        p.click("#nav [data-screen=progress]")
        assert "Not in your plan now" in p.inner_text(".trends")

BROWSERS = 4

def run_share(tests):
    """One browser working through its share of the scenarios -> [(name, seconds, error or None)]"""
    out = []
    with app() as a:
        for name, test in tests:
            t, err = time.time(), None
            try:
                test(a)
            except Exception:
                err = traceback.format_exc()
            out.append((name, time.time() - t, err))
    return out

def main():
    want = "_".join(sys.argv[1:])
    tests = [(n, f) for n, f in globals().items() if n.startswith("test_") and want in n]
    if not tests:
        sys.exit(f"no scenario matches {want!r}")
    shares = [s for s in (tests[i::BROWSERS] for i in range(BROWSERS)) if s]
    with ThreadPoolExecutor(len(shares)) as pool:
        results = [r for share in pool.map(run_share, shares) for r in share]
    for name, secs, err in results:
        print(f"{'FAIL' if err else 'ok  '} {name} ({secs:.1f}s)" + (f"\n{err}" if err else ""))
    return 1 if any(err for _, _, err in results) else 0

if __name__ == "__main__":
    sys.exit(main())
