import express from 'express';
import eventsRouter from './routes/events';
import { errorHandler } from './errors';

const app = express();
app.use(express.json());

app.get('/health', (_req, res) => {
  res.json({ status: 'ok' });
});
app.use('/events', eventsRouter);
app.use(errorHandler);

export default app;
