"""API explorer: routes read from a backend's code, and requests proxied only to the run's running backend."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from core.api_routes import discover

SHOP = Path(__file__).resolve().parent.parent / "practice" / "repos" / "shop" / "backend"


def test_express_routes_with_mount_prefix():
    eps = {(e["method"], e["path"]) for e in discover(SHOP)}
    assert {("GET", "/health"), ("GET", "/products"), ("POST", "/products"), ("GET", "/products/:id")} <= eps


def test_python_and_java_routes(tmp_path):
    (tmp_path / "app.py").write_text("router = APIRouter(prefix='/api')\n@router.get('/items/{id}')\ndef f(): ...\n"
                                     "@app.route('/old', methods=['GET', 'POST'])\ndef g(): ...\n")
    (tmp_path / "C.java").write_text('@RestController @RequestMapping("/orders") public class C {\n'
                                     '@PostMapping("/{id}/pay") void pay() {}\n}\n')
    (tmp_path / "test_app.py").write_text("@app.get('/not-a-route')\n")
    eps = {(e["method"], e["path"]) for e in discover(tmp_path)}
    assert ("GET", "/api/items/{id}") in eps and ("POST", "/old") in eps and ("GET", "/old") in eps
    assert ("POST", "/orders/{id}/pay") in eps
    assert ("GET", "/not-a-route") not in eps                 # test files are skipped


def test_call_goes_only_to_the_running_backend(tmp_path, monkeypatch):
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"path": self.path}).encode())

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    from control import dashboard_api
    rd = tmp_path / "r-1"
    rd.mkdir()
    (rd / "app_backend.json").write_text(json.dumps({"url": f"http://127.0.0.1:{srv.server_port}"}))
    monkeypatch.setattr(dashboard_api, "_pick", lambda run: rd)
    out = dashboard_api.api_app_call(dashboard_api.CallBody(method="GET", path="/products?inStock=true"), run="r-1")
    assert out["ok"] and out["status"] == 200 and json.loads(out["text"])["path"] == "/products?inStock=true"
    bad = dashboard_api.api_app_call(dashboard_api.CallBody(method="GET", path="//evil.example.com/x"), run="r-1")
    assert not bad["ok"]
    none = dashboard_api.api_app_call(dashboard_api.CallBody(part="frontend", path="/"), run="r-1")
    assert not none["ok"] and "Run app" in none["error"]
    srv.shutdown()


def test_fastapi_empty_path_under_prefix(tmp_path):
    (tmp_path / "todos.py").write_text("router = APIRouter(prefix='/todos', tags=['todos'])\n"
                                       "@router.get('', response_model=list)\ndef f(): ...\n")
    assert ("GET", "/todos") in {(e["method"], e["path"]) for e in discover(tmp_path)}
