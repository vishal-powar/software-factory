# Requirements: Todo API

A small REST API to create, list, complete and delete todos.

## User stories

- As a user I can add a todo so that I remember tasks
- As a user I can mark a todo done

## Acceptance criteria

| Id | Criterion |
| --- | --- |
| AC-1 | POST /todos with a non-empty title returns 201 and the todo with id, title, done=false |
| AC-2 | POST /todos with an empty title returns 422 |
| AC-3 | GET /todos returns all todos as a list |
| AC-4 | PATCH /todos/{id} with done=true marks it done; unknown id returns 404 |
| AC-5 | DELETE /todos/{id} removes it and returns 204 |

## Non-functional

- Runs in Docker
- GET /health returns 200

## Assumptions

- No authentication required
- Data stored in SQLite
