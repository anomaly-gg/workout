"""The app used the way a person uses it, in Chrome. Run: python _dev/test_app.py"""
import sys, traceback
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

def main():
    failed = 0
    with app() as a:
        for name, test in [(n, f) for n, f in globals().items() if n.startswith("test_")]:
            try:
                test(a); print("ok  ", name)
            except Exception:
                failed += 1; print("FAIL", name); traceback.print_exc(file=sys.stdout)
    return 1 if failed else 0

if __name__ == "__main__":
    sys.exit(main())
