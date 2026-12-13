# Windows setup. Run from the factory folder in PowerShell:  .\setup.ps1
# Creates .venv with Python 3.12, installs the factory and Aider (Aider does not support 3.14 yet),
# then runs the doctor check.
$ErrorActionPreference = "Stop"
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "Installing uv (Python package manager)..."
    powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
    $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
}
uv venv .venv --python 3.12
.\.venv\Scripts\Activate.ps1
uv pip install -r requirements.txt
uv tool install --python 3.12 aider-chat==0.86.2   # pinned: agents/builder.py reads its output (AIDER_VERSION)
if (-not (Test-Path .env)) { Copy-Item .env.example .env; Write-Host "Created .env - fill in your keys." }
python factory.py doctor
