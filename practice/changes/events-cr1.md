Change request from the events team:

1. Rename the field `seatsLeft` to `availableSeats` in every event response.
2. The event list is getting long. GET /events must return one page instead of the full list:
   `?page=` and `?pageSize=` (defaults 1 and 10, pageSize at most 50; anything else is a validation error), and the
   response becomes `{ "items": [...events, soonest first...], "total": <number of matching events>, "page": <n>,
   "pageSize": <n> }`. The `city` filter keeps working.
