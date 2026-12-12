// Applies db/migrations/*.sql in name order, once each (recorded in schema_migrations).
import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import type pg from 'pg'
import { createPool } from '../src/db.js'

const dir = join(import.meta.dirname, '..', 'db', 'migrations')

export async function migrate(pool: pg.Pool): Promise<string[]> {
  await pool.query('CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, applied_at TIMESTAMPTZ DEFAULT NOW())')
  const done = new Set((await pool.query<{ name: string }>('SELECT name FROM schema_migrations')).rows.map((r) => r.name))
  const applied: string[] = []
  for (const name of readdirSync(dir).filter((f) => f.endsWith('.sql')).sort()) {
    if (done.has(name)) continue
    await pool.query(readFileSync(join(dir, name), 'utf8'))
    await pool.query('INSERT INTO schema_migrations (name) VALUES ($1)', [name])
    applied.push(name)
  }
  return applied
}

if (process.argv[1] === import.meta.filename) {
  const pool = createPool()
  migrate(pool)
    .then((a) => console.log(a.length ? `applied: ${a.join(', ')}` : 'up to date'))
    .finally(() => pool.end())
}
