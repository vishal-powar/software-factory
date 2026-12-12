import Fastify, { type FastifyInstance } from 'fastify'
import type { TaskStore } from './store.js'

export function buildApp(store: TaskStore): FastifyInstance {
  const app = Fastify({ logger: false })

  app.get('/health', async () => ({ status: 'ok' }))

  app.get('/api/tasks', async () => store.list())

  app.post<{ Body: { title: string } }>(
    '/api/tasks',
    {
      schema: {
        body: {
          type: 'object',
          required: ['title'],
          properties: { title: { type: 'string', minLength: 1, maxLength: 120 } },
        },
      },
    },
    async (req, reply) => {
      const task = await store.create(req.body.title.trim())
      return reply.code(201).send(task)
    },
  )

  app.patch<{ Params: { id: string }; Body: { done: boolean } }>(
    '/api/tasks/:id',
    {
      schema: {
        params: { type: 'object', properties: { id: { type: 'string', pattern: '^[0-9]+$' } } },
        body: { type: 'object', required: ['done'], properties: { done: { type: 'boolean' } } },
      },
    },
    async (req, reply) => {
      const task = await store.setDone(Number(req.params.id), req.body.done)
      if (!task) return reply.code(404).send({ error: 'task not found' })
      return task
    },
  )

  return app
}
