Change request from the library team:

Members are keeping too many books. A member may have at most 3 loans that are not yet returned; borrowing a 4th
book must be refused with a conflict error and a message saying the limit is 3. Also, every loan returned by the API
should include "days_left": the number of days until its due date (0 on the due date, negative when overdue).
