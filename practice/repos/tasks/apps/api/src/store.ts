import type { Pool } from 'pg'

export interface Task {
  id: number
  title: string
  done: boolean
  created_at: string
}

export interface TaskStore {
  list(): Promise<Task[]>
  create(title: string): Promise<Task>
  setDone(id: number, done: boolean): Promise<Task | null>
}

export function pgStore(pool: Pool): TaskStore {
  return {
    async list() {
      const r = await pool.query<Task>('SELECT id, title, done, created_at FROM tasks ORDER BY created_at DESC, id DESC')
      return r.rows
    },
    async create(title) {
      const r = await pool.query<Task>(
        'INSERT INTO tasks (title) VALUES ($1) RETURNING id, title, done, created_at',
        [title],
      )
      return r.rows[0]
    },
    async setDone(id, done) {
      const r = await pool.query<Task>(
        'UPDATE tasks SET done = $2 WHERE id = $1 RETURNING id, title, done, created_at',
        [id, done],
      )
      return r.rows[0] ?? null
    },
  }
}

export function memoryStore(seed: Task[] = []): TaskStore {
  const tasks = [...seed]
  let next = tasks.reduce((m, t) => Math.max(m, t.id), 0) + 1
  return {
    async list() {
      return [...tasks].sort((a, b) => b.created_at.localeCompare(a.created_at) || b.id - a.id)
    },
    async create(title) {
      const t = { id: next++, title, done: false, created_at: new Date().toISOString() }
      tasks.push(t)
      return t
    },
    async setDone(id, done) {
      const t = tasks.find((x) => x.id === id)
      if (!t) return null
      t.done = done
      return t
    },
  }
}
