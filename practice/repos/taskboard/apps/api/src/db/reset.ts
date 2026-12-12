// Drops everything, migrates and seeds: the database as from a fresh clone.
import { fileURLToPath } from 'node:url';
import { pool } from './client.js';
import { migrate } from './migrate.js';
import { seed } from './seed.js';

export async function reset() {
  await pool.query('DROP SCHEMA public CASCADE; CREATE SCHEMA public;');
  await migrate();
  await seed();
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  reset().then(() => pool.end()).catch((e) => { console.error(e); process.exit(1); });
}
