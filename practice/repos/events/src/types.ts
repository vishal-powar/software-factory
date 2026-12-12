export interface Event {
  id: number;
  title: string;
  city: string;
  date: string; // YYYY-MM-DD
  capacity: number;
}

export type NewEvent = Omit<Event, 'id'>;
