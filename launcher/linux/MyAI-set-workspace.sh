#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec env MYAI_PICK_WORKSPACE=1 bash "$ROOT/MyAI.sh"
