# 01 · Setting up a machine (Windows)

1. Install: Git, Docker Desktop (start it), Node.js 22 LTS, Python 3.12+ (3.14 is fine for the factory;
   the setup script creates a 3.12 environment because Aider does not support 3.14 yet).
2. In PowerShell, in the factory folder: `.\setup.ps1`. It installs `uv`, creates `.venv`, installs the factory
   and Aider, creates `.env` from `.env.example`, and runs `python factory.py doctor`.
3. Fill `.env`: `GROQ_API_KEY` (console.groq.com → API Keys), `OPENROUTER_API_KEY` (openrouter.ai → Keys).
   Never paste keys anywhere else.
4. Optional local fallback model: install Ollama, then `ollama pull qwen2.5-coder:7b`.
5. Run `python factory.py doctor` until every line says OK.

If PowerShell blocks the script: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, then run it again.
