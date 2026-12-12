# {{app_name}}

Built by the Software Factory from the `python-fastapi` template.

```
python -m venv .venv && .venv/bin/pip install -r requirements.txt   # Windows: .venv\Scripts\pip
.venv/bin/python -m pytest -q
.venv/bin/python -m uvicorn app.main:app --port 8000
docker build -t {{app_name}} . && docker run -p 8000:8000 {{app_name}}
```
