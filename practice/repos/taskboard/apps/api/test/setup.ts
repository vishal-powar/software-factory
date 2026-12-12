// Every test file starts from the sample data (the API tests need the database: pnpm db:up first).
import { afterAll, beforeAll } from 'vitest';
import { pool } from '../src/db/client.js';
import { reset } from '../src/db/reset.js';

beforeAll(async () => { await reset(); });
afterAll(async () => { await pool.end(); });
