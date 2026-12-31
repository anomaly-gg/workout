"""The real app in Chrome, for tests: its own server on a free port, a fresh phone-sized page per scenario,
nothing from the internet (YouTube, sync), and any error on the page is a failure."""
import json, threading
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent

class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a): pass

class App:
    def __init__(self, browser, base):
        self.browser, self.base = browser, base

    @contextmanager
    def open(self, **store):
        """A page opened on index.html with `store` already saved on the device (history=..., levels=..., ...)."""
        ctx = self.browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True, reduced_motion="reduce")
        errors = []
        ctx.route(lambda url: not url.startswith(self.base), lambda r: r.abort())
        page = ctx.new_page()
        page.set_default_timeout(5000)
        page.on("pageerror", lambda e: errors.append(str(e)))
        saved = {f"wo_{k}_v2": json.dumps(v) for k, v in store.items()}
        page.add_init_script("if (!localStorage.seeded) { Object.assign(localStorage, %s, { seeded: 1 }); }" % json.dumps(saved))
        page.goto(self.base + "/index.html")
        try:
            yield page
            assert not errors, f"errors on the page: {errors}"
        finally:
            ctx.close()

@contextmanager
def app():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(ROOT)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome")
            yield App(browser, f"http://127.0.0.1:{srv.server_port}")
            browser.close()
    finally:
        srv.shutdown()
