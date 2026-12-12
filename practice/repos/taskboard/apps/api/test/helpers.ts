import { buildApp } from '../src/app.js';

export const app = buildApp();

export async function login(email = 'demo@example.com', password = 'demo1234'): Promise<string> {
  const res = await app.inject({ method: 'POST', url: '/auth/login', payload: { email, password } });
  return res.json().token as string;
}

export const auth = (token: string) => ({ authorization: `Bearer ${token}` });
