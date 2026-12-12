import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { useParams } from 'react-router';
import { api } from '../api';

export default function TasksPage() {
  const projectId = Number(useParams().id);
  const qc = useQueryClient();
  const [title, setTitle] = useState('');
  const { data, isLoading } = useQuery({ queryKey: ['tasks', projectId], queryFn: () => api.tasks(projectId) });
  const refresh = () => qc.invalidateQueries({ queryKey: ['tasks', projectId] });
  const add = useMutation({ mutationFn: (t: string) => api.addTask(projectId, t), onSuccess: () => { setTitle(''); refresh(); } });
  const toggle = useMutation({ mutationFn: (t: { id: number; done: boolean }) => api.setDone(t.id, t.done), onSuccess: refresh });
  if (isLoading) return <p>Loading…</p>;
  return (
    <main>
      <h1>Tasks</h1>
      <form onSubmit={(e) => { e.preventDefault(); if (title.trim()) add.mutate(title); }}>
        <label>New task <input value={title} onChange={(e) => setTitle(e.target.value)} /></label>
        <button type="submit">Add</button>
      </form>
      {(data ?? []).length === 0 ? <p>No tasks yet.</p> : (
        <ul>
          {(data ?? []).map((t) => (
            <li key={t.id}>
              <label>
                <input type="checkbox" checked={t.done} onChange={(e) => toggle.mutate({ id: t.id, done: e.target.checked })} />
                {t.title}
              </label>
            </li>
          ))}
        </ul>
      )}
    </main>
  );
}
