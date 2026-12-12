import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import type pg from 'pg'
import { createPool } from '../src/db.js'

export async function seed(pool: pg.Pool): Promise<void> {
  await pool.query(readFileSync(join(import.meta.dirname, '..', 'db', 'seed.sql'), 'utf8'))
}

if (process.argv[1] === import.meta.filename) {
  const pool = createPool()
  seed(pool)
    .then(() => console.log('sample data loaded'))
    .finally(() => pool.end())
}
