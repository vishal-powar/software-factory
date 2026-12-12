# Design

## Blueprint

```yaml
app_name: todo-api
mode: new
app_type: generic
parts:
- role: backend
  stack: python-fastapi
  db: sqlite
auth: mock
deploy:
  docker: true
  compose: true
  push_image: false
budgets:
  minutes: 75
  max_attempts: 3
assumptions:
- No stack named in the spec; chose python-fastapi (default backend)
```

## Data model

- Todo: id int, title str (required, non-empty), done bool (default false)

## API

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/todos` | Create (AC-1, AC-2) |
| GET | `/todos` | List (AC-3) |
| PATCH | `/todos/{id}` | Mark done (AC-4) |
| DELETE | `/todos/{id}` | Delete (AC-5) |
