#!/usr/bin/env sh
# macOS / Linux / WSL setup:  sh setup.sh
set -e
command -v uv >/dev/null 2>&1 || curl -LsSf https://astral.sh/uv/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
uv venv .venv --python 3.12
. .venv/bin/activate
uv pip install -r requirements.txt
uv tool install --python 3.12 aider-chat==0.86.2   # pinned: agents/builder.py reads its output (AIDER_VERSION)
[ -f .env ] || { cp .env.example .env; echo "Created .env - fill in your keys."; }
python factory.py doctor
