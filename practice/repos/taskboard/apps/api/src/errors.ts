import type { FastifyError, FastifyReply, FastifyRequest } from 'fastify';
import { ZodError } from 'zod';

export class AppError extends Error {
  constructor(public status: number, public code: string, message: string) {
    super(message);
  }
}

export function errorHandler(err: FastifyError | Error, _req: FastifyRequest, reply: FastifyReply) {
  if (err instanceof AppError) {
    return reply.status(err.status).send({ code: err.code, message: err.message });
  }
  if (err instanceof ZodError) {
    const first = err.issues[0];
    return reply.status(400).send({ code: 'validation_error', message: `${first.path.join('.') || 'body'}: ${first.message}` });
  }
  const status = (err as FastifyError).statusCode ?? 500;
  if (status < 500) return reply.status(status).send({ code: 'bad_request', message: err.message });
  return reply.status(500).send({ code: 'internal_error', message: 'Something went wrong' });
}
