const app = require('./app');

const port = Number(process.env.PORT) || 3000;
app.listen(port, () => {
  process.stdout.write(`shop-api listening on ${port}\n`);
});
