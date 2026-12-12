import { describe, expect, it } from 'vitest';
import { app, login } from './helpers.js';

describe('auth', () => {
  it('health answers ok', async () => {
    expect((await app.inject({ method: 'GET', url: '/health' })).json()).toEqual({ status: 'ok' });
  });

  it('signs in with the demo user', async () => {
    expect(await login()).toBeTypeOf('string');
  });

  it('rejects a wrong password with a JSON error', async () => {
    const res = await app.inject({ method: 'POST', url: '/auth/login', payload: { email: 'demo@example.com', password: 'nope' } });
    expect(res.statusCode).toBe(401);
    expect(res.json().code).toBe('invalid_credentials');
  });
});
