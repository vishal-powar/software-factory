const express = require('express');
const cors = require('cors');
const products = require('./routes/products');
const { errorHandler } = require('./errors');

const app = express();
app.use(cors());
app.use(express.json());

app.get('/health', (req, res) => res.json({ status: 'ok' }));
app.use('/products', products);
app.use(errorHandler);

module.exports = app;
