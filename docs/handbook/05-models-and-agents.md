# 05 · Models and agents

**Gateway (`llm/gateway.py`)** — `call_model(chain, messages, log=..., agent=...)`:
tries each `provider:model` of the chain; on HTTP 429 waits for `retry-after` (max 30 s); after 2 failures moves
on (`fallback` event); records tokens (`llm_call` event). `FACTORY_MOCK_LLM=1` returns `llm/mock/<agent>.json`.

**Agents (`agents/base.py: run_agent`)**: fills `llm/prompts/<agent>.md` with `{variables}`, asks for JSON,
extracts the JSON even if the model adds prose, validates it against `llm/schemas/<schema>`, and on failure sends
the error back to the model (up to `max_retries`).

| Agent | Prompt | Output | Status |
| --- | --- | --- | --- |
| requirements | requirements.md | title, criteria (AC-n), ui, assumptions | M0 |
| architect | architect.md | blueprint + data model + endpoints | M0 |
| planner | planner.md | tasks with criteria and files | M0 |
| test_writer, builder (Aider), fixer, reviewer | | | M1–M2 |

**Change a model:** edit the chain in `config/models.yaml`. **Change behaviour:** edit the prompt file; keep the
example JSON in the prompt in sync with the schema.
