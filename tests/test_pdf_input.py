"""PDF input: problem statements and change requests can be PDFs. Text is read locally (0 tokens).
Test PDFs are built in memory, so no fixture files and no network."""
import base64
import io
import json
import os
from pathlib import Path

import pytest
from pypdf import PdfWriter

from core import pdf_input
from core.pdf_input import PdfInputError, extract_text, read_instructions


def _pdf(*pages: str) -> bytes:
    """A small, valid PDF with one text line per given page (Helvetica). An empty string = a page with no text."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None,
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for text in pages:
        lines = text.split("\n") if text else []
        body = "".join(f"BT /F1 11 Tf 50 {780 - 14 * i} Td ({ln.replace('(', '[').replace(')', ']')}) Tj ET\n"
                       for i, ln in enumerate(lines))
        objs.append(f"<< /Length {len(body)} >>\nstream\n{body}endstream")
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {len(objs)} 0 R "
                    f"/Resources << /Font << /F1 3 0 R >> >> >>")
        kids.append(f"{len(objs)} 0 R")
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    out, offsets = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


@pytest.fixture(autouse=True)
def _quiet_console(monkeypatch):
    """factory.main() turns on console lines and may set mock mode; keep that from leaking into other tests."""
    monkeypatch.setenv("FACTORY_CONSOLE", "0")
    monkeypatch.setenv("FACTORY_MOCK_LLM", os.environ.get("FACTORY_MOCK_LLM", ""))
    monkeypatch.chdir(Path(__file__).resolve().parent.parent)


SPEC = "Build a todo app.\nUsers can add, complete and delete todos.\nTodos have a title and a due date."


# ------------------------------------------------------------------ the reader
def test_extracts_text_of_every_page_in_order():
    text = extract_text(_pdf(SPEC, "Page two: filter by status."))
    assert "Build a todo app." in text and "Todos have a title and a due date." in text
    assert text.index("Build a todo app.") < text.index("Page two: filter by status.")


def test_tidies_whitespace_and_joins_hyphenated_words():
    text = extract_text(_pdf("Users can regis-\nter with an email.\n\n\n\n\nThen log in.   "))
    assert "register with an email." in text
    assert "\n\n\n" not in text and not any(ln.endswith(" ") for ln in text.splitlines())


def test_reads_a_path_as_well_as_bytes(tmp_path):
    p = tmp_path / "problem.pdf"
    p.write_bytes(_pdf(SPEC))
    assert "Build a todo app." in extract_text(p)


def test_no_readable_text_is_refused_as_scanned():
    with pytest.raises(PdfInputError, match="no readable text"):
        extract_text(_pdf("", ""))
    with pytest.raises(PdfInputError, match="no readable text"):
        extract_text(_pdf("1", "2", "3"))                     # only page numbers: a scan
    assert extract_text(_pdf("Add CSV export.")) == "Add CSV export."   # a short change request is real text


def test_encrypted_pdf_is_refused():
    w = PdfWriter()
    w.add_blank_page(612, 792)
    w.encrypt("secret")
    buf = io.BytesIO()
    w.write(buf)
    with pytest.raises(PdfInputError, match="password"):
        extract_text(buf.getvalue())


def test_not_a_pdf_is_refused():
    with pytest.raises(PdfInputError, match="not a readable PDF"):
        extract_text(b"hello, I am plain text")


def test_too_big_and_too_many_pages_are_refused(monkeypatch):
    monkeypatch.setattr(pdf_input, "MAX_BYTES", 100)
    with pytest.raises(PdfInputError, match="MB"):
        extract_text(_pdf(SPEC))
    monkeypatch.setattr(pdf_input, "MAX_BYTES", 10 * 1024 * 1024)
    monkeypatch.setattr(pdf_input, "MAX_PAGES", 1)
    with pytest.raises(PdfInputError, match="pages"):
        extract_text(_pdf(SPEC, SPEC))


def test_read_instructions_reads_text_files_as_before(tmp_path):
    md = tmp_path / "problem.md"
    md.write_text("# Todo\nAdd todos", encoding="utf-8")
    assert read_instructions(md) == "# Todo\nAdd todos"
    pdf = tmp_path / "problem.PDF"
    pdf.write_bytes(_pdf(SPEC))
    assert "Build a todo app." in read_instructions(pdf)


# ------------------------------------------------------------------ command line
def test_cli_run_with_a_pdf_spec_keeps_the_original(monkeypatch, tmp_path):
    import factory
    from core import supervisor
    pdf = tmp_path / "problem.pdf"
    pdf.write_bytes(_pdf(SPEC))
    made = {}

    def fake_create(spec, *a, **k):
        made["spec"] = spec
        return "r-test"
    monkeypatch.setattr(supervisor, "create_run", fake_create)
    monkeypatch.setattr(supervisor, "run_dir_for", lambda rid: tmp_path / "runs" / rid)
    monkeypatch.setattr(supervisor, "Supervisor", lambda rid: type("S", (), {"run": lambda self: "done"})())
    (tmp_path / "runs" / "r-test").mkdir(parents=True)
    rc = factory.main(["run", "--spec", str(pdf)])
    assert rc in (0, None) and "Build a todo app." in made["spec"]
    assert (tmp_path / "runs" / "r-test" / "input" / "problem.pdf").read_bytes() == pdf.read_bytes()


def test_cli_unreadable_pdf_prints_the_reason_and_exits_2(tmp_path, capsys):
    import factory
    pdf = tmp_path / "scan.pdf"
    pdf.write_bytes(_pdf(""))
    assert factory.main(["run", "--spec", str(pdf)]) == 2
    assert "no readable text" in capsys.readouterr().out


def test_cli_change_with_a_pdf_file(monkeypatch, tmp_path):
    import factory
    from core import supervisor
    rd = tmp_path / "r-x"
    rd.mkdir()
    monkeypatch.setattr(supervisor, "run_dir_for", lambda rid: rd)
    (rd / "heartbeat").write_text("")                     # a running factory: the change is only saved
    pdf = tmp_path / "cr.pdf"
    pdf.write_bytes(_pdf("Users must be able to filter todos by status."))
    assert factory.main(["change", "r-x", "--file", str(pdf)]) == 0
    assert "filter todos by status" in (rd / "changes" / "cr-1.md").read_text(encoding="utf-8")
    assert (rd / "changes" / "cr-1.pdf").read_bytes() == pdf.read_bytes()


# ------------------------------------------------------------------ drop folder
def test_inbox_takes_pdfs_and_keeps_a_copy(monkeypatch, tmp_path):
    from core import changes
    inbox, rd = tmp_path / "inbox", tmp_path / "r-x"
    inbox.mkdir()
    rd.mkdir()
    monkeypatch.setattr(changes, "INBOX", inbox)
    (inbox / "cr.pdf").write_bytes(_pdf("Add a search box."))
    assert changes.ingest_inbox(rd) == 1
    assert "Add a search box." in (rd / "changes" / "cr-1.md").read_text(encoding="utf-8")
    assert (rd / "changes" / "cr-1.pdf").exists()
    assert not (inbox / "cr.pdf").exists() and list(inbox.glob("cr.pdf.*.done"))


def test_inbox_unreadable_pdf_is_marked_failed_and_the_run_goes_on(monkeypatch, tmp_path):
    from core import changes
    from core.events import read_events
    inbox, rd = tmp_path / "inbox", tmp_path / "r-x"
    inbox.mkdir()
    rd.mkdir()
    monkeypatch.setattr(changes, "INBOX", inbox)
    (inbox / "scan.pdf").write_bytes(_pdf(""))
    assert changes.ingest_inbox(rd) == 0
    assert list(inbox.glob("scan.pdf.*.failed")) and not (rd / "changes" / "cr-1.md").exists()
    ev = [e for e in read_events(rd) if e["type"] == "change_request_failed"]
    assert ev and "no readable text" in ev[0]["data"]["reason"]


# ------------------------------------------------------------------ control screen
def test_extract_pdf_endpoint(monkeypatch):
    monkeypatch.setenv("FACTORY_MOCK_LLM", "1")
    from fastapi.testclient import TestClient
    from control.api import app
    c = TestClient(app)
    ok = c.post("/api/extract-pdf", json={"name": "p.pdf", "data_base64": base64.b64encode(_pdf(SPEC, "x")).decode()})
    body = ok.json()
    assert body["ok"] and "Build a todo app." in body["text"] and body["pages"] == 2 and body["chars"] > 20
    bad = c.post("/api/extract-pdf", json={"name": "s.pdf", "data_base64": base64.b64encode(_pdf("")).decode()})
    assert bad.json() == {"ok": False, "error": bad.json()["error"]} and "no readable text" in bad.json()["error"]
    junk = c.post("/api/extract-pdf", json={"name": "s.pdf", "data_base64": "%%%not base64"})
    assert junk.json()["ok"] is False


def test_failed_change_shows_as_a_notice():
    from control.dashboard_api import NOTICES
    msg = NOTICES["change_request_failed"]({"file": "scan.pdf", "reason": "This PDF has no readable text"})
    assert "scan.pdf" in msg and "no readable text" in msg


def test_ui_has_attach_pdf_in_both_modals():
    html = Path("ui/themes/default/index.html").read_text(encoding="utf-8")
    assert html.count('accept=".pdf') == 2
    assert "extract-pdf" in Path("ui/themes/default/dashboard.js").read_text(encoding="utf-8")
    assert "/api/extract-pdf" in json.loads(Path("control/openapi.json").read_text(encoding="utf-8"))["paths"]
