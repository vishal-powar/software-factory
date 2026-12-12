import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '../api';
import TasksPage from './TasksPage';

vi.mock('../api', () => ({
  api: { tasks: vi.fn(), addTask: vi.fn(), setDone: vi.fn(), signedIn: () => true },
}));

function renderAt(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Routes><Route path="/projects/:id" element={<TasksPage />} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('TasksPage', () => {
  beforeEach(() => vi.clearAllMocks());
  afterEach(() => cleanup());

  it('lists the tasks of the project', async () => {
    vi.mocked(api.tasks).mockResolvedValue([
      { id: 1, projectId: 1, title: 'Write the landing page', done: false, createdAt: '' },
    ]);
    renderAt('/projects/1');
    expect(await screen.findByText('Write the landing page')).toBeTruthy();
    expect(api.tasks).toHaveBeenCalledWith(1);
  });

  it('adds a task', async () => {
    vi.mocked(api.tasks).mockResolvedValue([]);
    vi.mocked(api.addTask).mockResolvedValue({ id: 2, projectId: 1, title: 'New', done: false, createdAt: '' });
    renderAt('/projects/1');
    await userEvent.type(await screen.findByLabelText('New task'), 'New');
    await userEvent.click(screen.getByRole('button', { name: 'Add' }));
    expect(api.addTask).toHaveBeenCalledWith(1, 'New');
  });
});
