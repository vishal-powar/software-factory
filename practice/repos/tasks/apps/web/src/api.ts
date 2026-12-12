export interface Task {
  id: number
  title: string
  done: boolean
  created_at: string
}

async function json<T>(r: Response): Promise<T> {
  if (!r.ok) throw new Error(`request failed (${r.status})`)
  return (await r.json()) as T
}

export const api = {
  list: () => fetch('/api/tasks').then((r) => json<Task[]>(r)),
  create: (title: string) =>
    fetch('/api/tasks', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title }),
    }).then((r) => json<Task>(r)),
  setDone: (id: number, done: boolean) =>
    fetch(`/api/tasks/${id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ done }),
    }).then((r) => json<Task>(r)),
}
