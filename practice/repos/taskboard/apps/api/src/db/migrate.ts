// Applies every .sql file in src/db/migrations, in name order, once (tracked in the _migrations table).
import { readdirSync, readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { pool } from './client.js';

export async function migrate() {
  const dir = join(dirname(fileURLToPath(import.meta.url)), 'migrations');
  await pool.query('CREATE TABLE IF NOT EXISTS _migrations (name TEXT PRIMARY KEY)');
  const done = new Set((await pool.query('SELECT name FROM _migrations')).rows.map((r) => r.name as string));
  for (const file of readdirSync(dir).filter((f) => f.endsWith('.sql')).sort()) {
    if (done.has(file)) continue;
    await pool.query(readFileSync(join(dir, file), 'utf8'));
    await pool.query('INSERT INTO _migrations (name) VALUES ($1)', [file]);
  }
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  migrate().then(() => pool.end()).catch((e) => { console.error(e); process.exit(1); });
}
