import { Event, NewEvent } from './types';

const seed: Event[] = [
  { id: 1, title: 'TypeScript meetup', city: 'Pune', date: '2027-01-15', capacity: 2 },
  { id: 2, title: 'Cloud summit', city: 'Mumbai', date: '2027-02-03', capacity: 100 },
  { id: 3, title: 'Design day', city: 'Pune', date: '2027-01-08', capacity: 30 },
];

let events: Event[] = [];
let nextId = 1;

export function reset(): void {
  events = seed.map((e) => ({ ...e }));
  nextId = seed.length + 1;
}

export function listEvents(city?: string): Event[] {
  const list = city ? events.filter((e) => e.city.toLowerCase() === city.toLowerCase()) : events;
  return [...list].sort((a, b) => a.date.localeCompare(b.date));
}

export function getEvent(id: number): Event | undefined {
  return events.find((e) => e.id === id);
}

export function addEvent(data: NewEvent): Event {
  const event = { id: nextId++, ...data };
  events.push(event);
  return event;
}

reset();
