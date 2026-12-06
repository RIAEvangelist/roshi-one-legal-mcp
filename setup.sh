#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
echo "Setting up Roshi's One Legal MCP..."
if [ ! -d "$ROOT/.venv" ]; then
  python3 -m venv "$ROOT/.venv"
fi
"$ROOT/.venv/bin/python" -m pip install --upgrade pip
"$ROOT/.venv/bin/python" -m pip install -e "$ROOT"
echo "Roshi's One Legal MCP installed! Checking One Legal account setup..."
"$ROOT/.venv/bin/python" -m one_legal_mcp.cli ensure-setup || true
echo "Ready! Run: $ROOT/.venv/bin/roshi-one-legal-cli doctor"
