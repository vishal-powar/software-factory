Automated tests call an API that answers with an error when something is not in the right state. For each test and
each state error below, find out whether the test meets the error.

State errors in the API contract:
{errors}

For each test that makes such a call, one entry per state error of that call:
- kind: "missing" when the error means something was not created or done before the call; "already" when it means
  something was already done or is in a forbidden state.
- needs: in a few words, what must have been created or done before the call so that a "missing" error does not happen.
- line: the ONE line of the test, copied exactly, that creates or does precisely that before the call. null when no
  line does it. A line that creates something else does not count, and a title or a comment never counts.
- expects: the status the test expects from the call.
Reply with ONE JSON object and nothing else:
{"checks": [{"test": "<test name>", "call": "POST /x", "error": "409 ...", "kind": "missing", "needs": "...",
"line": null, "expects": 200}]}

Tests:
{tests}
