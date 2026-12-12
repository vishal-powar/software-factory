import cors from '@fastify/cors';
import jwt from '@fastify/jwt';
import Fastify from 'fastify';
import { env } from './env.js';
import { errorHandler } from './errors.js';
import { authRoutes } from './routes/auth.js';
import { projectRoutes } from './routes/projects.js';

export function buildApp() {
  const app = Fastify();
  app.register(cors, { origin: true });
  app.register(jwt, { secret: env.jwtSecret });
  app.setErrorHandler(errorHandler);
  app.get('/health', async () => ({ status: 'ok' }));
  app.register(authRoutes);
  app.register(projectRoutes);
  return app;
}
