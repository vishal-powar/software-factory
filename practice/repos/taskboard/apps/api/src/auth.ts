import { createHash } from 'node:crypto';
import type { FastifyReply, FastifyRequest } from 'fastify';
import { AppError } from './errors.js';

export function hashPassword(password: string): string {
  return createHash('sha256').update(`taskboard:${password}`).digest('hex');
}

export interface UserClaims { id: number; email: string }

declare module '@fastify/jwt' {
  interface FastifyJWT { user: UserClaims }
}

export async function requireUser(req: FastifyRequest, _reply: FastifyReply) {
  try {
    await req.jwtVerify();
  } catch {
    throw new AppError(401, 'unauthorized', 'sign in first');
  }
}
