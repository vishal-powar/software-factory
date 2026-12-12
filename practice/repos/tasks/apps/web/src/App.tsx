import { type FormEvent, useEffect, useState } from 'react'
import { api, type Task } from './api'

export function App() {
  const [tasks, setTasks] = useState<Task[]>([])
  const [title, setTitle] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    api
      .list()
      .then(setTasks)
      .catch(() => setError('Could not load tasks.'))
      .finally(() => setLoading(false))
  }, [])

  async function add(e: FormEvent) {
    e.preventDefault()
    if (!title.trim()) return
    try {
      const t = await api.create(title.trim())
      setTasks((ts) => [t, ...ts])
      setTitle('')
      setError(null)
    } catch {
      setError('Could not add the task.')
    }
  }

  async function toggle(t: Task) {
    try {
      const updated = await api.setDone(t.id, !t.done)
      setTasks((ts) => ts.map((x) => (x.id === t.id ? updated : x)))
    } catch {
      setError('Could not update the task.')
    }
  }

  return (
    <main>
      <h1>Tasks</h1>
      <form onSubmit={add}>
        <label htmlFor="title">New task</label>
        <input id="title" name="title" value={title} maxLength={120} onChange={(e) => setTitle(e.target.value)} />
        <button type="submit">Add</button>
      </form>
      {error && <p role="alert">{error}</p>}
      {loading ? (
        <p>Loading...</p>
      ) : tasks.length === 0 ? (
        <p>No tasks yet.</p>
      ) : (
        <ul>
          {tasks.map((t) => (
            <li key={t.id}>
              <label>
                <input type="checkbox" checked={t.done} onChange={() => toggle(t)} /> {t.title}
              </label>
            </li>
          ))}
        </ul>
      )}
    </main>
  )
}
