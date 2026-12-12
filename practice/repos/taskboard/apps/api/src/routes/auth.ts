import { eq } from 'drizzle-orm';
import type { FastifyInstance } from 'fastify';
import { z } from 'zod';
import { hashPassword } from '../auth.js';
import { db } from '../db/client.js';
import { users } from '../db/schema.js';
import { AppError } from '../errors.js';

const Login = z.object({ email: z.string().email(), password: z.string().min(1) });

export async function authRoutes(app: FastifyInstance) {
  app.post('/auth/login', async (req) => {
    const { email, password } = Login.parse(req.body);
    const [user] = await db.select().from(users).where(eq(users.email, email.toLowerCase()));
    if (!user || user.passwordHash !== hashPassword(password)) {
      throw new AppError(401, 'invalid_credentials', 'wrong email or password');
    }
    return { token: app.jwt.sign({ id: user.id, email: user.email }), user: { id: user.id, name: user.name } };
  });
}
