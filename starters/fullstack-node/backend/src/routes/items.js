const express = require('express');
const store = require('../store');
const { AppError } = require('../errors');

const router = express.Router();

router.get('/', (req, res) => {
  res.json(store.listItems());
});

router.post('/', (req, res) => {
  const { name } = req.body || {};
  if (typeof name !== 'string' || !name.trim()) {
    throw new AppError(400, 'validation_error', 'name is required');
  }
  res.status(201).json(store.addItem(name.trim()));
});

module.exports = router;
