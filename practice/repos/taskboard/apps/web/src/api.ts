// Every call to the API goes through here (base URL from VITE_API_URL, default the local API).
const BASE = import.meta.env.VITE_API_URL ?? 'http://localhost:3000';

export interface Project { id: number; name: string }
export interface Task { id: number; projectId: number; title: string; done: boolean; createdAt: string }

let token: string | null = typeof localStorage !== 'undefined' ? localStorage.getItem('token') : null;

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    ...init,
    headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}) },
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.message ?? `HTTP ${res.status}`);
  return data as T;
}

export const api = {
  async login(email: string, password: string) {
    const r = await call<{ token: string }>('/auth/login', { method: 'POST', body: JSON.stringify({ email, password }) });
    token = r.token;
    localStorage.setItem('token', r.token);
  },
  signedIn: () => Boolean(token),
  projects: () => call<Project[]>('/projects'),
  tasks: (projectId: number) => call<Task[]>(`/projects/${projectId}/tasks`),
  addTask: (projectId: number, title: string) =>
    call<Task>(`/projects/${projectId}/tasks`, { method: 'POST', body: JSON.stringify({ title }) }),
  setDone: (id: number, done: boolean) => call<Task>(`/tasks/${id}`, { method: 'PATCH', body: JSON.stringify({ done }) }),
};
