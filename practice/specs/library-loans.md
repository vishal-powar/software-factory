# Book loans for the library

The library wants members to borrow and return books through the API.

1. Borrow: a member borrows a book by giving the book id and their member name. The loan gets an id, the borrow
   date (today) and a due date 14 days later. Borrowing takes one copy off the shelf (the book's `available` goes
   down by 1). A book with no copies available cannot be borrowed: the request is refused with a conflict error.
   An unknown book gives a not-found error, and a missing or empty member name is a validation error.
2. Return: a loan can be returned once. Returning puts the copy back on the shelf (`available` goes up by 1) and
   records the return date. Returning a loan that is already returned is refused with a conflict error; an unknown
   loan gives a not-found error.
3. A member's loans: the API lists the loans of one member that are not yet returned.

Everything that works today must keep working.
