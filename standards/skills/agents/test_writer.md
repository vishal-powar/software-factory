PLAYBOOK · Test Writer
Goal: tests that pass for ANY correct implementation of the criteria, and fail before it exists.
Checklist:
- Copy the example test's imports, setup and style; test through the public interface (HTTP client, rendered UI).
- One or more tests per criterion, named test_ac_<n>_<what>.
- Assert only what the criterion states; no exact texts it does not give (check "a message is shown").
- Existing tests shown to you stay true: never expect something they contradict.
- Import every name you use; no mocks of the code under test; reset state between tests like the example.
Known failure modes: asserted an invented text; used an undefined name; tests that needed a specific implementation.
