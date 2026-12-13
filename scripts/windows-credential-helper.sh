#!/usr/bin/env bash
# Reuse the Windows Git Credential Manager login from WSL; no secrets are stored here.
set -euo pipefail
export PATH="$PATH:$HOME/.local/bin"
exec "${C930_WINDOWS_GIT:-git.exe}" credential-manager "$@"
