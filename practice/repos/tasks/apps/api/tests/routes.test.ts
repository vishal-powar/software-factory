import { describe, expect, it } from 'vitest'
import { buildApp } from '../src/app.js'
import { memoryStore } from '../src/store.js'

const seeded = () =>
  buildApp(
    memoryStore([
      { id: 1, title: 'Old', done: false, created_at: '2026-01-01T00:00:00.000Z' },
      { id: 2, title: 'New', done: true, created_at: '2026-01-02T00:00:00.000Z' },
    ]),
  )

describe('tasks api', () => {
  it('reports health', async () => {
    const r = await seeded().inject({ method: 'GET', url: '/health' })
    expect(r.statusCode).toBe(200)
    expect(r.json()).toEqual({ status: 'ok' })
  })

  it('lists tasks newest first', async () => {
    const r = await seeded().inject({ method: 'GET', url: '/api/tasks' })
    expect(r.json().map((t: { title: string }) => t.title)).toEqual(['New', 'Old'])
  })

  it('creates a task', async () => {
    const app = seeded()
    const r = await app.inject({ method: 'POST', url: '/api/tasks', payload: { title: '  Call mum ' } })
    expect(r.statusCode).toBe(201)
    expect(r.json()).toMatchObject({ id: 3, title: 'Call mum', done: false })
  })

  it('rejects a missing or too long title', async () => {
    const app = seeded()
    expect((await app.inject({ method: 'POST', url: '/api/tasks', payload: {} })).statusCode).toBe(400)
    const long = { title: 'x'.repeat(121) }
    expect((await app.inject({ method: 'POST', url: '/api/tasks', payload: long })).statusCode).toBe(400)
  })

  it('marks a task done, 404 for an unknown one', async () => {
    const app = seeded()
    const r = await app.inject({ method: 'PATCH', url: '/api/tasks/1', payload: { done: true } })
    expect(r.json()).toMatchObject({ id: 1, done: true })
    expect((await app.inject({ method: 'PATCH', url: '/api/tasks/99', payload: { done: true } })).statusCode).toBe(404)
  })
})
