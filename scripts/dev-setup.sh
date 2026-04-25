#!/usr/bin/env bash
set -euo pipefail

# Ensure pre-commit is installed (choose your tool: pipx, pip, or poetry)
if ! command -v pre-commit >/dev/null 2>&1; then
  echo "Installing pre-commit via pipx..."
  pipx install pre-commit || pip install pre-commit
fi

# Install hooks for commit and push
pre-commit install --hook-type pre-commit --hook-type pre-push

# Run once over the repo to normalize everything
pre-commit run --all-files || true

echo "✅ pre-commit hooks installed. You're ready to go."
