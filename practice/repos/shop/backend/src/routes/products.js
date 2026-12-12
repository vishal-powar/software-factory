const express = require('express');
const store = require('../store');
const { AppError } = require('../errors');

const router = express.Router();

function validate(body) {
  const { name, price, stock } = body || {};
  if (typeof name !== 'string' || !name.trim()) throw new AppError(400, 'validation_error', 'name is required');
  if (typeof price !== 'number' || price < 0) throw new AppError(400, 'validation_error', 'price must be >= 0');
  if (!Number.isInteger(stock) || stock < 0) throw new AppError(400, 'validation_error', 'stock must be an integer >= 0');
  return { name: name.trim(), price, stock };
}

router.get('/', (req, res) => {
  res.json(store.all());
});

router.get('/:id', (req, res) => {
  const product = store.get(Number(req.params.id));
  if (!product) throw new AppError(404, 'not_found', `product ${req.params.id} not found`);
  res.json(product);
});

router.post('/', (req, res) => {
  res.status(201).json(store.add(validate(req.body)));
});

module.exports = router;
