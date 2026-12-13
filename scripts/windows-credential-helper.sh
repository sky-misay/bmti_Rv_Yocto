#!/usr/bin/env bash
# Reuse the Windows Git Credential Manager login from WSL; no secrets are stored here.
set -euo pipefail
exec git.exe credential-manager "$@"
