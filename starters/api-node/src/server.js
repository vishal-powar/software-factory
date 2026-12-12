const app = require('./app');

const port = Number(process.env.PORT) || 3000;
app.listen(port, () => {
  process.stdout.write(`api listening on ${port}\n`);
});
