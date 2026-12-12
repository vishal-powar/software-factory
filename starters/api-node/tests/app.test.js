const request = require('supertest');
const app = require('../src/app');
const store = require('../src/store');

beforeEach(() => store.reset());

test('health answers ok', async () => {
  const res = await request(app).get('/health');
  expect(res.body).toEqual({ status: 'ok' });
});

test('example: creates an item and rejects an empty name with a JSON error', async () => {
  const ok = await request(app).post('/items').send({ name: 'first' });
  expect(ok.status).toBe(201);
  const bad = await request(app).post('/items').send({ name: '' });
  expect(bad.status).toBe(400);
  expect(bad.body.code).toBe('validation_error');
});
