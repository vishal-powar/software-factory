const request = require('supertest');
const app = require('../src/app');
const store = require('../src/store');

beforeEach(() => store.reset());

test('health answers ok', async () => {
  const res = await request(app).get('/health');
  expect(res.status).toBe(200);
  expect(res.body).toEqual({ status: 'ok' });
});

test('lists all products', async () => {
  const res = await request(app).get('/products');
  expect(res.status).toBe(200);
  expect(res.body).toHaveLength(4);
});

test('gets one product or 404 with a JSON error', async () => {
  expect((await request(app).get('/products/1')).body.name).toBe('Notebook');
  const res = await request(app).get('/products/99');
  expect(res.status).toBe(404);
  expect(res.body.code).toBe('not_found');
});

test('creates a product and validates input', async () => {
  const ok = await request(app).post('/products').send({ name: 'Mug', price: 250, stock: 3 });
  expect(ok.status).toBe(201);
  expect(ok.body.id).toBe(5);
  const bad = await request(app).post('/products').send({ name: '', price: -1, stock: 1 });
  expect(bad.status).toBe(400);
  expect(bad.body.code).toBe('validation_error');
});
