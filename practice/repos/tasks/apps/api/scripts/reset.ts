// Drop everything, migrate, load sample data: the database as a fresh clone would have it.
import { createPool } from '../src/db.js'
import { migrate } from './migrate.js'
import { seed } from './seed.js'

const pool = createPool()
try {
  await pool.query('DROP SCHEMA public CASCADE; CREATE SCHEMA public;')
  await migrate(pool)
  await seed(pool)
  console.log('database reset: migrated and sample data loaded')
} finally {
  await pool.end()
}
