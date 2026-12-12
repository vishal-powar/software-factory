# Registrations for events

People want to register for events through the API.

1. Register: a person registers for an event with their name and email. The registration gets an id and the
   registration time. An event cannot take more registrations than its capacity: when it is full, the request is
   refused with a conflict error. The same email cannot register twice for the same event (conflict error).
   A missing name or an invalid email is a validation error; an unknown event gives a not-found error.
2. Cancel: a registration can be cancelled, which frees its seat. Cancelling an unknown registration gives a
   not-found error.
3. List: the API lists the registrations of one event.
4. Seats: every event returned by the API shows `seatsLeft`: its capacity minus its registrations.

Everything that works today must keep working.
