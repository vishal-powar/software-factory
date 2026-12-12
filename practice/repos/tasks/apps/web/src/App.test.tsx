import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { App } from './App'

const reply = (body: unknown, status = 200) =>
  Promise.resolve(new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } }))

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('App', () => {
  it('shows the tasks from the api', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(() =>
      reply([{ id: 1, title: 'Buy milk', done: false, created_at: '2026-01-01T00:00:00Z' }]),
    )
    render(<App />)
    expect(await screen.findByText('Buy milk')).toBeTruthy()
  })

  it('shows an empty state', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(() => reply([]))
    render(<App />)
    expect(await screen.findByText('No tasks yet.')).toBeTruthy()
  })

  it('adds a task', async () => {
    const fetch = vi.spyOn(globalThis, 'fetch')
    fetch.mockImplementationOnce(() => reply([]))
    fetch.mockImplementationOnce(() => reply({ id: 2, title: 'Call mum', done: false, created_at: '2026-01-02T00:00:00Z' }, 201))
    render(<App />)
    await screen.findByText('No tasks yet.')
    fireEvent.change(screen.getByLabelText('New task'), { target: { value: 'Call mum' } })
    fireEvent.click(screen.getByRole('button', { name: 'Add' }))
    expect(await screen.findByText('Call mum')).toBeTruthy()
    expect(fetch).toHaveBeenLastCalledWith('/api/tasks', expect.objectContaining({ method: 'POST' }))
  })

  it('shows an error when loading fails', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(() => reply({}, 500))
    render(<App />)
    expect((await screen.findByRole('alert')).textContent).toBe('Could not load tasks.')
  })
})
