"""agents.builder.context_first (P1.1): what a weak model otherwise invents is in every builder request, whatever the
model's limit: the API contract, the task's tests, the data model, what the project's modules export (frontend) and
the last failure. The files to edit come after that: whole if they fit, else by region. A made-up project at made-up
limits; the models are faked, the sections and the requests are the real ones."""
import json
from types import SimpleNamespace

import pytest

from agents import builder
from core import build_loop, contract, guards, repo
from core import state as st
from core import test_context as tc
from core.settings import config
from tests.test_budget import limits  # noqa: F401 - a fixture
from tests.test_fixes_13dec import _Log

PAGE, NEW, TEST = "src/pages/InvoicePage.tsx", "src/components/ReminderForm.tsx", "src/components/task_1.test.tsx"
FAILURE = ("Build errors:\nsrc/components/ReminderForm.tsx(3,10): error TS2305: Module '\"@/api/client\"' has no exported "
           "member 'apiClient'.\n" + "more output of the build\n" * 200)
CONTEXT = ["POST /invoices/:id/reminders", 'it("sends a reminder for the invoice"', "Invoice { id number, customerId string",
           "request<T>(path: string, init: { method?: string; body?: unknown } = {}): Promise<T>", "error TS2305"]
FILES = {
    "src/types.ts": "export interface Invoice {\n  id: number;\n  customerId: string;\n}\n",
    "src/api/client.ts": "const BASE = '/api';\nfunction headers() {\n  return {};\n}\n"
                         "export async function request<T>(path: string, init: { method?: string; body?: unknown } = {}): "
                         "Promise<T> {\n  const r = await fetch(BASE + path, init);\n  return r.json();\n}\n"
                         "export const get = <T>(path: string) => request<T>(path);\n",
    "src/api/invoices.ts": "import { get } from './client';\nimport type { Invoice } from '../types';\n"
                           "export const useInvoice = (id: number) => get<Invoice>(`/invoices/${id}`);\n",
    "src/components/Money.tsx": "import { get } from '@/api/client';\n"
                                "export function Money({ amount }: { amount: number }) {\n  return <b>{amount}</b>;\n}\n",
    TEST: "import { ReminderForm } from './ReminderForm';\n\n// the form sends the invoice's number\n"
          "describe('ReminderForm', () => {\n  it(\"sends a reminder for the invoice\", async () => {\n"
          "    /* arrange */\n    render(<ReminderForm invoiceId={7} />);\n  });\n});\n",
}


def _project(tmp_path, page_kb: float, **extra):
    """(sup, part folder, task) of a frontend task in a made-up project whose page to edit has this size."""
    pdir, rd = tmp_path / "web", tmp_path / "run"
    row = "      <div className=\"row\">{invoice.name}</div>\n"
    page = ("import { useInvoice } from '@/api/invoices';\nimport { Money } from '../components/Money';\n\n"
            "export function InvoicePage() {\n  const invoice = useInvoice(1);\n  return (\n    <section>\n"
            + row * int(page_kb * 1024 / len(row)) + "    </section>\n  );\n}\n")
    for rel, text in {**FILES, PAGE: page, **extra}.items():
        (pdir / rel).parent.mkdir(parents=True, exist_ok=True)
        (pdir / rel).write_text(text)
    (rd / "docs").mkdir(parents=True)
    (rd / "docs" / "requirements.json").write_text(json.dumps(
        {"criteria": [{"id": "AC-1", "text": "A person sends a reminder for an invoice"}]}))
    (rd / "docs" / "contract.json").write_text(json.dumps({"endpoints": [
        {"task": 1, "method": "POST", "path": "/invoices/:id/reminders", "request": "{ note: string }"}]}))
    sup = SimpleNamespace(rd=rd, existing_repo=True, log=_Log(), state=SimpleNamespace(extra={}),
                          read_json=lambda name: json.loads((rd / "docs" / name).read_text()))
    return sup, pdir, st.Task(id=1, title="Send a reminder for an invoice", part="frontend", criteria=["AC-1"],
                              files=[PAGE, NEW])


def _build(monkeypatch, sup, pdir, task, limit: str, on: bool = True,
           reply: str = "") -> list[tuple[str, str, list[str]]]:
    """One retry of the task on a model with this limit: [(step, text sent, files in the chat)] of every request."""
    spec = config("agents")["builder"]
    monkeypatch.setitem(spec, "context_first", on)
    monkeypatch.setitem(spec, "max_output_tokens", 1000)
    monkeypatch.setitem(config("models")["chains"], spec["model_chain"], ["x:" + limit])
    monkeypatch.setitem(config("models")["providers"], "x", {"base_url": "http://localhost:1"})
    monkeypatch.setattr(builder, "mock_llm", lambda: False)
    monkeypatch.setattr(builder.shutil, "which", lambda name: "aider")
    monkeypatch.setattr(guards, "pace", lambda *a, **k: 0.0)
    monkeypatch.setattr("core.trail.save_prompt", lambda *a, **k: None)
    sent = []

    def aider(cmd, *a, **k):
        sent.append(("aider", cmd[cmd.index("--message") + 1], [c for c in cmd if c in (PAGE, NEW, TEST)]))
        return "Applied edit to x\nTokens: 3.0k sent, 200 received.", 0, False

    def model(chain, messages, **k):
        sent.append(("pick" if k.get("json_mode") else "edit", "\n".join(m["content"] for m in messages), []))
        return json.dumps({"ranges": [{"file": PAGE, "start": 5, "end": 9}]}) if k.get("json_mode") else \
            reply or f"{NEW}\n<<<<<<< SEARCH\n=======\nexport const ReminderForm = () => null;\n>>>>>>> REPLACE\n"
    monkeypatch.setattr(builder, "run_aider", aider)
    monkeypatch.setattr("llm.gateway.call_model", model)
    sections = [("API contract", contract.text_for(sup.rd, task)), ("conventions", "c" * 2000)]
    secs = build_loop._call_conventions(sup, pdir, task, "frontend", sections, [TEST])
    ok, out = builder.build_task(pdir, task.model_dump(), build_loop._criteria(sup, task.criteria), secs, FAILURE,
                                 [*task.files, TEST], log=sup.log, attempt=2, existing_repo=True, read_files=[])
    assert ok, out
    return sent


@pytest.mark.parametrize("limit,most", [("4k", 4000), ("8k", 8000), ("32k", 32000), ("none", 10 ** 9)])
def test_every_request_carries_the_context_and_the_failure(limits, monkeypatch, tmp_path, limit, most):  # noqa: F811
    sup, pdir, task = _project(tmp_path, page_kb=9.5)
    step, text, chat = _build(monkeypatch, sup, pdir, task, limit)[-1]
    assert [c for c in CONTEXT if c not in text] == []
    assert "arrange" not in text and "the form sends" not in text       # a test's comments are left out
    assert "not shown, do not edit them" not in text and TEST not in chat   # the test is there to read, not to edit
    own = builder.request_tokens(pdir, text, chat, [], 0, 1000) if step == "aider" else len(text) // 4 + 1000
    assert own <= most


@pytest.mark.parametrize("page_kb,steps", [(9, ["aider"]), (14, ["edit"]), (40, ["pick", "edit"])])
def test_the_files_to_edit_take_what_the_context_leaves(limits, monkeypatch, tmp_path, page_kb, steps):  # noqa: F811
    # whole through Aider; whole in the region edit's leaner request (no ~1,500-token system prompt), no pick call;
    # by the ranges the model picks
    sup, pdir, task = _project(tmp_path, page_kb)
    sent = _build(monkeypatch, sup, pdir, task, "8k")
    assert [s for s, _, _ in sent] == steps
    rows = (pdir / PAGE).read_text().count("row")
    if steps == ["aider"]:
        assert PAGE in sent[-1][2]
    else:
        assert (sent[-1][1].count("className=\"row\"") == rows) == (steps == ["edit"])
        assert ("NEED" in sent[-1][1]) == (steps != ["edit"])             # nothing more to ask for: all is shown


def test_a_reply_that_changes_nothing_is_no_edit(limits, monkeypatch, tmp_path):  # noqa: F811
    sup, pdir, task = _project(tmp_path, page_kb=14)
    asks = "I need to see the schema first.\n\nsrc/types.ts\n<<<<<<< SEARCH\n=======\n>>>>>>> REPLACE\n"
    with pytest.raises(AssertionError, match="I need to see the schema"):       # build_task answers ran_ok=False
        _build(monkeypatch, sup, pdir, task, "8k", reply=asks)


def test_off_the_request_is_the_old_one(limits, monkeypatch, tmp_path):  # noqa: F811
    sup, pdir, task = _project(tmp_path, page_kb=14)
    step, text, chat = _build(monkeypatch, sup, pdir, task, "8k", on=False)[-1]
    assert step == "aider" and PAGE in chat                             # the page whole, and for it these are missing
    assert "Invoice { id number" not in text and "request<T>(" not in text


def test_every_role_gets_the_context_sections(monkeypatch, tmp_path):
    sup, pdir, task = _project(tmp_path, page_kb=1)
    monkeypatch.setitem(config("agents")["builder"], "context_first", True)
    names = lambda role: [n for n, _ in build_loop._call_conventions(sup, pdir, task, role, [("API contract", "x")], [TEST])]
    for role in ("backend", "frontend"):
        assert names(role)[:4] == ["tests", "data model", "project files", "API contract"]


def test_long_context_is_shared_out_and_cut_at_a_line(limits):  # noqa: F811
    lines = lambda tag, n: "\n".join(f"{tag} line {i}" for i in range(n))
    secs = [("tests", lines("test", 900)), ("API contract", lines("contract", 5)), ("data model", lines("table", 900)),
            ("conventions", lines("style", 900))]
    spec = {"max_output_tokens": 1000, "context_first": True}
    cut, need = builder.fit_context(secs, "x:4k", spec)
    text = dict(cut)
    assert [n for n, _ in cut] == [n for n, _ in secs] and need >= {"tests", "API contract", "data model"}
    assert text["API contract"] == lines("contract", 5) and text["conventions"] == lines("style", 900)
    for name in ("tests", "data model"):                                # both long ones keep a fair part
        kept, note = text[name].rsplit("\n", 1)
        assert len(kept) > 1500 and dict(secs)[name].startswith(kept + "\n") and "cut" in note
    assert sum(len(text[n]) for n in need & set(text)) / 4 <= 3000 * builder.CONTEXT_SHARE + 20
    assert builder.fit_context(secs, "x:none", spec)[0] == secs         # room for all: nothing is cut
    assert builder.fit_context(secs, "x:4k", {"max_output_tokens": 1000}) == (secs, builder.REQUIRED_SECTIONS)


EXPORTS = [
    ("export async function api<T>(path: string, init: { query?: Record<string, V> } = {}): Promise<T> {\n  if (a) {}\n}\n",
     ["api<T>(path: string, init: { query?: Record<string, V> } = {}): Promise<T>"]),
    ("export function onError(handler: (e: Error) => void) {\n}\nfunction inner() {}\n",
     ["onError(handler: (e: Error) => void)"]),
    ("export const get = <T>(path: string, q?: Q) => api<T>(path, { q });\nexport const close = async () => {\n};\n",
     ["get<T>(path: string, q?: Q)", "close()"]),
    ("export function Table<T>({\n  columns, // shown left to right\n  rows,\n}: TableProps<T>) {\n  return 1;\n}\n",
     ["Table<T>({ columns, rows, }: TableProps<T>)"]),
    ("export const store = {\n  get: () => localStorage.getItem(KEY),\n  // the token, or: nothing\n"
     "  set: (token: string) => save(KEY, token),\n  async login(email: string) {\n    const r = await call(email);\n  },\n"
     "  size: 3,\n};\n", ["store { get(), set(token: string), login(email: string), size }"]),
    ("@Injectable({ providedIn: 'root' })\nexport class Api extends Base {\n  private http = inject(Http);\n"
     "  constructor(public status: number) { super(); }\n  get<T>(path: string): Observable<T> { return this.wrap(path); }\n"
     "  private wrap(p: string) { return p; }\n  async save(id: number) {\n    if (id) { run(id); }\n  }\n}\n",
     ["class Api extends Base { get<T>(path: string): Observable<T>, save(id: number) }"]),
    ("export const LIMIT = 20;\nexport const total = (1 + 2) * 3;\nexport const names: Record<string, string> = {\n"
     "  a: 'A, b: c',\n};\nexport const paths = { home: '/a, b: c', login: '/login' };\nexport enum Level { Low, High }\n",
     ["LIMIT", "total", "names: Record<string, string>", "paths { home, login }", "Level { Low, High }"]),
    ("export default function App({ user }) {\n}\n", ["default App({ user })"]),
    ("const router = make();\nexport default router;\n", ["default"]),
    ("export { Button, type ButtonProps, Card as Panel } from './x';\nexport * from './y';\n", ["Button", "Panel"]),
    ("export interface A { id: number }\nexport type B = A;\nexport type { C } from './c';\n", []),
]


@pytest.mark.parametrize("source,want", EXPORTS)
def test_exports_are_listed_with_their_parameters(tmp_path, source, want):
    (tmp_path / "m.ts").write_text(source)
    assert repo.exports(tmp_path, "m.ts") == want


def test_signatures_cover_what_the_files_import_and_what_that_imports(tmp_path):
    _, pdir, task = _project(tmp_path, page_kb=1)
    text = tc.signatures(pdir, task.files, "Send a reminder for an invoice")
    assert text.splitlines() == [
        "@/api/client: request<T>(path: string, init: { method?: string; body?: unknown } = {}): Promise<T>, "
        "get<T>(path: string)",                        # the page does not import it, but what the page imports does
        "@/api/invoices: useInvoice(id: number)",                                 # imported, and named by the task
        "@/components/Money: Money({ amount }: { amount: number })"]
    # a new file alone: what the files next to it import
    assert tc.signatures(pdir, [NEW], "").splitlines() == text.splitlines()[:1]
    assert tc.signatures(pdir, task.files, "Send a reminder for an invoice", limit=150).splitlines() == text.splitlines()[:1]


def test_the_tests_are_shown_without_comments(tmp_path):
    (tmp_path / "a.test.ts").write_text("import { a } from './a';\n\n/** two\n * lines */\n// one\nit('x', () => {\n"
                                        "  /* in */ a('/* text */');  // kept\n  a(1);\n  /* own line */\n});\n")
    (tmp_path / "test_b.py").write_text("# why\ndef test_b():\n    x = 1  # kept\n    assert x\n")
    assert tc.task_tests(tmp_path, ["a.test.ts", "gone.ts", "test_b.py"]) == (
        "--- a.test.ts ---\nimport { a } from './a';\nit('x', () => {\n  /* in */ a('/* text */');  // kept\n  a(1);\n});\n"
        "--- test_b.py ---\ndef test_b():\n    x = 1  # kept\n    assert x")


def test_signatures_without_an_alias_name_the_file(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "App.jsx").write_text("import { load } from './api';\nimport x from 'react';\n")
    (tmp_path / "src" / "api.js").write_text("export async function load() {\n}\n")
    assert tc.signatures(tmp_path, ["src/App.jsx"], "") == "src/api.js: load()"
    assert tc.signatures(tmp_path, ["src/gone/New.jsx"], "") == ""
