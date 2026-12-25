"""The data model an existing project declares, and the API contract step that takes its types from it (P1.0: the
contract said ids are strings where the project's are integers, because the step never saw the data model)."""
import re
from types import SimpleNamespace

import pytest

from core import contract
from core import state as st
from core import test_context as tc
from core.settings import ROOT

DRIZZLE = """import { integer, pgTable, serial, text } from "drizzle-orm/pg-core";
export const invoices = pgTable(
  "invoices",
  {
    id: serial("id").primaryKey(),
    customerId: text("customer_id").notNull(),
  },
  (t) => [index("invoices_customer_idx").on(t.customerId)],
);
export const customers = pgTable("customers", {
  id: text("id").primaryKey(),
});
"""
STYLES = {
    "drizzle": ("src/db/schema.ts", DRIZZLE, ["invoices { id serial, customerId text }", "customers { id text }"]),
    "typescript": ("src/types.ts", "export interface Invoice extends Base {\n  id: number;\n"
                   "  readonly customerId: string;\n  status?: 'open' | 'paid';\n}\n",
                   ["Invoice extends Base { id number, customerId string, status 'open' | 'paid' }"]),
    "pydantic": ("app/models.py", "class Invoice(BaseModel):\n    id: int\n    note: str | None = None\n"
                 "    lines: list[Line] = Field(default_factory=list)\n\n    def total(self) -> int:\n"
                 "        amount: int = 0\n        return amount\n",
                 ["Invoice(BaseModel) { id int, note str | None, lines list[Line] }"]),
    "sqlalchemy": ("app/models.py", "class Invoice(Base):\n    __tablename__ = 'invoices'\n"
                   "    id: Mapped[int] = mapped_column(primary_key=True)\n    code = Column(String(20))\n"
                   "    paid = db.Column(db.Boolean, default=False)\n",
                   ["Invoice(Base) { id int, code String, paid Boolean }"]),
    "django": ("shop/models.py", "class Invoice(models.Model):\n    number = models.CharField(max_length=20)\n"
               "    customer = models.ForeignKey(Customer, on_delete=models.CASCADE)\n",
               ["Invoice(models.Model) { number CharField, customer ForeignKey }"]),
    "sql": ("db/migrations/001_init.sql", 'CREATE TABLE IF NOT EXISTS "public"."invoices" (\n'
            '  "id" serial PRIMARY KEY NOT NULL, -- the number, not the code\n  total numeric(10, 2) DEFAULT 0,\n'
            "  created_at TIMESTAMPTZ DEFAULT NOW(),\n  CONSTRAINT positive CHECK (total IN (1, 2)),\n"
            "  UNIQUE (id, total)\n);\n", ["invoices { id serial, total numeric(10, 2), created_at TIMESTAMPTZ }"]),
    "sql in code": ("app/db.py", 'def setup(conn):\n    conn.execute("""CREATE TABLE invoices (id INTEGER PRIMARY KEY, '
                    'code TEXT)""")\n', ["invoices { id INTEGER, code TEXT }"]),
}


def _write(root, rel, text):
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    (root / rel).write_text(text, encoding="utf-8")


@pytest.mark.parametrize("style", STYLES)
def test_every_style_of_declaring_data_gives_names_and_types(style, tmp_path):
    rel, text, expected = STYLES[style]
    _write(tmp_path, rel, text)
    out = tc.data_model(tmp_path, "Send a reminder for an unpaid invoice of a customer")
    assert [ln.split(": ", 1)[1] for ln in out.splitlines()] == expected and rel in out


def test_only_the_tables_the_plan_talks_about_most_mentioned_first(tmp_path):
    _write(tmp_path, "src/schema.ts", "".join(
        f'export const {n} = pgTable("{n}", {{\n  id: serial("id").primaryKey(),\n}});\n'
        for n in ("staff", "customers", "invoices")))
    # the same table again as SQL (another naming style) is not repeated
    _write(tmp_path, "db/001.sql", "CREATE TABLE invoices (id serial);\nCREATE TABLE staff (id serial);\n")
    names = lambda text, **k: re.findall(r": (\w+) \{", tc.data_model(tmp_path, text, **k))
    plan = "Invoice reminders: remind a customer about each open invoice"
    assert names(plan) == ["invoices", "customers"]
    assert names(plan, limit=60) == ["invoices"]                           # cut at a whole line
    assert names("Something else entirely") == ["staff", "customers", "invoices"]    # no name matches: all of them


def test_the_table_itself_comes_before_longer_names_that_contain_its_word(tmp_path):
    """309a: tankCargoHistory and tankCleanings pushed the voyages table out of the room."""
    _write(tmp_path, "src/schema.ts", "".join(
        f"export interface {n} {{\n  id: number;\n}}\n"
        for n in ("InvoiceLineHistory", "InvoiceReminders", "Categories", "Invoices", "AppOptions")))
    out = tc.data_model(tmp_path, "Approve an invoice: the invoice of a category gets its reminder")
    assert re.findall(r": (\w+) \{", out) == ["Invoices", "InvoiceReminders", "Categories", "InvoiceLineHistory"]


def test_a_project_that_declares_no_data_has_no_data_model(tmp_path):
    _write(tmp_path, "src/db/seed/data.ts", "interface PenRow {\n  id: string;\n}\n")     # a seed script's own helper
    _write(tmp_path, "src/store.js", "const seed = [{ id: 1, name: 'Pen' }];\nconst store = {\n  all: () => seed,\n};\n")
    assert tc.data_model(tmp_path, "Sell a pen from the store") == ""


def test_the_contract_step_gets_the_data_model(monkeypatch, tmp_path):
    import agents.base as base
    _write(tmp_path, "src/db/schema.ts", DRIZZLE)
    _write(tmp_path, "src/routes/invoices.ts", 'app.get("/invoices", h);\n')
    (tmp_path / "run").mkdir()
    task = st.Task(id=1, title="Endpoint to remind a customer", criteria=["AC-1"], files=["src/routes/invoices.ts"],
                   part="backend")
    sup = SimpleNamespace(rd=tmp_path / "run", run_id="r-test", existing_repo=True, repo_context=lambda: "ctx",
                          read_json=lambda n: {"criteria": [{"id": "AC-1", "text": "A reminder of an invoice is sent"}]},
                          log=SimpleNamespace(emit=lambda *a, **k: None), doc=lambda *a: None,
                          state=SimpleNamespace(tasks=[task], extra={"profiles": {"backend": {}}, "workspace": str(tmp_path),
                                                                     "part_dirs": {"backend": "."}}))
    prompt = {}

    def fake_agent(name, variables, **k):
        prompt["text"] = base.render((ROOT / "llm" / "prompts" / "contract.md").read_text(encoding="utf-8"), variables)
        return {"endpoints": [{"path": "/invoices/:id/reminders"}]}
    monkeypatch.setattr(base, "run_agent", fake_agent)
    assert contract.make(sup)
    assert "invoices { id serial, customerId text }" in prompt["text"] and "customers { id text }" in prompt["text"]


def test_no_prompt_uses_the_contest_project_as_its_example():
    """An example from a repo we also test on hands the model its answer, right or wrong (the string ids)."""
    for p in (ROOT / "llm" / "prompts").glob("*.md"):
        assert not re.search(r"voyage|vessel|cargo|auto-?plan|generate plan", p.read_text(encoding="utf-8"), re.I), p.name
