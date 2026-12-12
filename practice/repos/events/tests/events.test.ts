import request from 'supertest';
import app from '../src/app';
import * as store from '../src/store';

beforeEach(() => store.reset());

test('health answers ok', async () => {
  const res = await request(app).get('/health');
  expect(res.body).toEqual({ status: 'ok' });
});

test('lists all events, soonest first', async () => {
  const res = await request(app).get('/events');
  expect(res.status).toBe(200);
  expect(res.body.map((e: { id: number }) => e.id)).toEqual([3, 1, 2]);
});

test('filters events by city', async () => {
  const res = await request(app).get('/events?city=pune');
  expect(res.body).toHaveLength(2);
});

test('gets one event or 404 with a JSON error', async () => {
  expect((await request(app).get('/events/2')).body.title).toBe('Cloud summit');
  const missing = await request(app).get('/events/99');
  expect(missing.status).toBe(404);
  expect(missing.body.code).toBe('not_found');
});

test('creates an event and validates input', async () => {
  const ok = await request(app).post('/events').send({ title: 'AI day', city: 'Delhi', date: '2027-03-01', capacity: 50 });
  expect(ok.status).toBe(201);
  expect(ok.body.id).toBe(4);
  const bad = await request(app).post('/events').send({ title: 'X', city: 'Y', date: 'soon', capacity: 5 });
  expect(bad.status).toBe(400);
  expect(bad.body.code).toBe('validation_error');
});
