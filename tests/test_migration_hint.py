from agents.builder import migration_hint


def test_schema_task_gets_the_migrations_folder(tmp_path):
    m = tmp_path / "src" / "db" / "migrations"
    m.mkdir(parents=True)
    (m / "0001_init.sql").write_text("create table t (id int);")
    (tmp_path / "node_modules" / "x" / "migrations").mkdir(parents=True)
    note, latest = migration_hint(tmp_path, ["src/db/schema.ts", "src/routes/a.ts"])
    assert latest == "src/db/migrations/0001_init.sql"
    assert "src/db/migrations/0002_<name>.sql" in note


def test_no_hint_without_schema_file_or_migrations(tmp_path):
    assert migration_hint(tmp_path, ["src/routes/a.ts"]) == ("", None)
    assert migration_hint(tmp_path, ["src/db/schema.ts"]) == ("", None)
