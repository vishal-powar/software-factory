import { Router } from 'express';
import * as store from '../store';
import { AppError } from '../errors';
import { NewEvent } from '../types';

const router = Router();

function validate(body: Record<string, unknown>): NewEvent {
  const { title, city, date, capacity } = body || {};
  if (typeof title !== 'string' || !title.trim()) throw new AppError(400, 'validation_error', 'title is required');
  if (typeof city !== 'string' || !city.trim()) throw new AppError(400, 'validation_error', 'city is required');
  if (typeof date !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(date)) {
    throw new AppError(400, 'validation_error', 'date must be YYYY-MM-DD');
  }
  if (!Number.isInteger(capacity) || (capacity as number) < 1) {
    throw new AppError(400, 'validation_error', 'capacity must be a whole number of 1 or more');
  }
  return { title: title.trim(), city: city.trim(), date, capacity: capacity as number };
}

router.get('/', (req, res) => {
  const city = typeof req.query.city === 'string' ? req.query.city : undefined;
  res.json(store.listEvents(city));
});

router.get('/:id', (req, res) => {
  const event = store.getEvent(Number(req.params.id));
  if (!event) throw new AppError(404, 'not_found', `event ${req.params.id} not found`);
  res.json(event);
});

router.post('/', (req, res) => {
  res.status(201).json(store.addEvent(validate(req.body)));
});

export default router;
