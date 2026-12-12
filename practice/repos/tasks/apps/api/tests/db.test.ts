import { afterAll, beforeAll, describe, expect, it } from 'vitest'
import { createPool } from '../src/db.js'
import { pgStore } from '../src/store.js'
import { migrate } from '../scripts/migrate.js'

describe.skipIf(!process.env.DATABASE_URL)('postgres store', () => {
  const pool = createPool()
  const store = pgStore(pool)

  beforeAll(async () => {
    await migrate(pool)
  })
  afterAll(async () => {
    await pool.end()
  })

  it('creates, lists and completes a task', async () => {
    const t = await store.create('db test task')
    expect((await store.list()).some((x) => x.id === t.id)).toBe(true)
    expect(await store.setDone(t.id, true)).toMatchObject({ id: t.id, done: true })
    expect(await store.setDone(-1, true)).toBeNull()
    await pool.query('DELETE FROM tasks WHERE id = $1', [t.id])
  })
})
