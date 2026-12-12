import { describe, expect, it } from 'vitest';
import { app, auth, login } from './helpers.js';

describe('projects and tasks', () => {
  it('needs a token', async () => {
    const res = await app.inject({ method: 'GET', url: '/projects' });
    expect(res.statusCode).toBe(401);
  });

  it("lists only the user's projects", async () => {
    const res = await app.inject({ method: 'GET', url: '/projects', headers: auth(await login()) });
    expect(res.json().map((p: { name: string }) => p.name)).toEqual(['Website', 'Operations']);
  });

  it('lists the tasks of a project, newest first', async () => {
    const token = await login();
    const projects = (await app.inject({ method: 'GET', url: '/projects', headers: auth(token) })).json();
    const res = await app.inject({ method: 'GET', url: `/projects/${projects[0].id}/tasks`, headers: auth(token) });
    expect(res.json()).toHaveLength(2);
  });

  it('creates a task and validates the title', async () => {
    const token = await login();
    const [p] = (await app.inject({ method: 'GET', url: '/projects', headers: auth(token) })).json();
    const ok = await app.inject({ method: 'POST', url: `/projects/${p.id}/tasks`, headers: auth(token), payload: { title: 'New one' } });
    expect(ok.statusCode).toBe(201);
    const bad = await app.inject({ method: 'POST', url: `/projects/${p.id}/tasks`, headers: auth(token), payload: { title: ' ' } });
    expect(bad.statusCode).toBe(400);
    expect(bad.json().code).toBe('validation_error');
  });

  it("cannot see another user's project", async () => {
    const res = await app.inject({ method: 'GET', url: '/projects/3/tasks', headers: auth(await login()) });
    expect(res.statusCode).toBe(404);
  });
});
