import { and, desc, eq } from 'drizzle-orm';
import type { FastifyInstance } from 'fastify';
import { z } from 'zod';
import { requireUser } from '../auth.js';
import { db } from '../db/client.js';
import { projects, tasks } from '../db/schema.js';
import { AppError } from '../errors.js';

const NewTask = z.object({ title: z.string().trim().min(1, 'title is required').max(200) });
const PatchTask = z.object({ done: z.boolean() });
const Id = z.coerce.number().int().positive();

async function ownProject(userId: number, projectId: number) {
  const [p] = await db.select().from(projects).where(and(eq(projects.id, projectId), eq(projects.ownerId, userId)));
  if (!p) throw new AppError(404, 'not_found', `project ${projectId} not found`);
  return p;
}

export async function projectRoutes(app: FastifyInstance) {
  app.addHook('onRequest', requireUser);

  app.get('/projects', async (req) => {
    return db.select().from(projects).where(eq(projects.ownerId, req.user.id)).orderBy(projects.id);
  });

  app.get('/projects/:id/tasks', async (req) => {
    const project = await ownProject(req.user.id, Id.parse((req.params as { id: string }).id));
    return db.select().from(tasks).where(eq(tasks.projectId, project.id)).orderBy(desc(tasks.createdAt), desc(tasks.id));
  });

  app.post('/projects/:id/tasks', async (req, reply) => {
    const project = await ownProject(req.user.id, Id.parse((req.params as { id: string }).id));
    const { title } = NewTask.parse(req.body);
    const [task] = await db.insert(tasks).values({ projectId: project.id, title }).returning();
    return reply.status(201).send(task);
  });

  app.patch('/tasks/:id', async (req) => {
    const id = Id.parse((req.params as { id: string }).id);
    const { done } = PatchTask.parse(req.body);
    const [task] = await db.select().from(tasks).where(eq(tasks.id, id));
    if (!task) throw new AppError(404, 'not_found', `task ${id} not found`);
    await ownProject(req.user.id, task.projectId);
    const [updated] = await db.update(tasks).set({ done }).where(eq(tasks.id, id)).returning();
    return updated;
  });
}
