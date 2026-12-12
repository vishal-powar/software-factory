# 04 · Events and metrics (core/events.py, core/metrics.py)

Every step appends one line to `runs/<id>/events.jsonl`:
`{"ts", "run", "seq", "phase", "task", "type", "data"}`. Secrets are masked before writing.

| Event type | Emitted when | Feeds metric |
| --- | --- | --- |
| run_start / run_end | run begins / ends (`data.status`) | elapsed time, status |
| phase_start / phase_end | each phase | time per phase |
| llm_call | every model reply (`role`, `model`, tokens, latency) | tokens by agent and model |
| fallback / rate_limit | gateway switches model / gets HTTP 429 | fallbacks, rate limits |
| retry | an agent or task attempt is retried (`error_hash`) | loops: retries, repeated errors |
| stuck | a task or the run gives up | stuck tasks |
| human | pause / stop / restart from the Control API | human interventions |
| answer | a person answers a question | human interventions |
| override | pre-run override | pre-run overrides |
| question, doc_written, task_start, test_result, commit, revert, health, error | as named | tests, commits, health |

**Add a metric:** emit a new event where it happens (`self.log.emit("my_type", ...)`), then count it in
`core/metrics.py: compute()`. The Control API and screen pick it up from `/runs/{id}/metrics`.
