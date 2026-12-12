// Sample data: one demo user with two projects and a few tasks.
import { fileURLToPath } from 'node:url';
import { hashPassword } from '../auth.js';
import { db, pool } from './client.js';
import { projects, tasks, users } from './schema.js';

export async function seed() {
  const [demo] = await db.insert(users)
    .values({ email: 'demo@example.com', name: 'Demo User', passwordHash: hashPassword('demo1234') })
    .returning();
  const [other] = await db.insert(users)
    .values({ email: 'other@example.com', name: 'Other User', passwordHash: hashPassword('other1234') })
    .returning();
  const [web, ops] = await db.insert(projects)
    .values([{ ownerId: demo.id, name: 'Website' }, { ownerId: demo.id, name: 'Operations' }])
    .returning();
  await db.insert(projects).values({ ownerId: other.id, name: 'Private plans' });
  await db.insert(tasks).values([
    { projectId: web.id, title: 'Write the landing page' },
    { projectId: web.id, title: 'Fix the footer links', done: true },
    { projectId: ops.id, title: 'Renew the certificate' },
  ]);
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  seed().then(() => pool.end()).catch((e) => { console.error(e); process.exit(1); });
}
