const express = require('express');
const cors = require('cors');
const items = require('./routes/items');
const { errorHandler } = require('./errors');

const app = express();
app.use(cors()); // the frontend (another port) calls this API from the browser
app.use(express.json());

app.get('/health', (req, res) => res.json({ status: 'ok' }));
app.use('/items', items); // example resource: follow its pattern, replace or extend it
app.use(errorHandler);

module.exports = app;
