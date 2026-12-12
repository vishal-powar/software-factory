"""Browser check against a tiny local page. Skipped when Playwright or its Chromium is not installed."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from tools import browser

PAGE = b"""<!doctype html><html><body>
<input name="title"><button onclick="var li=document.createElement('li');
li.textContent=document.querySelector('[name=title]').value;document.querySelector('ul').appendChild(li)">Add</button>
<ul></ul></body></html>"""


def _chromium_ok() -> bool:
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            p.chromium.launch().close()
        return True
    except Exception:  # noqa: BLE001
        return False


needs_browser = pytest.mark.skipif(not _chromium_ok(), reason="playwright + chromium not installed")


@pytest.fixture
def site():
    class H(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(PAGE)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


@needs_browser
def test_click_through_with_screenshots(site, tmp_path):
    out = tmp_path / "factory-logs" / "screenshots"
    r = browser.check(site, [
        {"goto": "/"},
        {"fill": "input[name=title]", "value": "Buy milk"},
        {"click": "role=button[name='Add']"},
        {"expect_text": "Buy milk", "name": "todo added"},
    ], out)
    assert r["ok"], r["error"]
    assert len(r["screenshots"]) == 4 and (out / "04-todo-added.png").exists()
    assert json.loads((out / "browser-check.json").read_text(encoding="utf-8"))["ok"] is True


@needs_browser
def test_failing_step_stops_with_screenshot(site, tmp_path):
    r = browser.check(site, [{"expect_text": "Not on the page", "timeout_ms": 500}, {"click": "text=Add"}], tmp_path)
    assert not r["ok"] and r["failed_step"] == 2                   # step 1 is the automatic goto "/"
    assert len(r["steps"]) == 2 and r["steps"][1]["screenshot"]


def test_never_raises_without_a_server(tmp_path):
    r = browser.check("http://127.0.0.1:1", [{"goto": "/", "timeout_ms": 2000}], tmp_path)
    assert r["ok"] is False and r["error"]
    assert (tmp_path / "browser-check.json").exists()
