#!/usr/bin/env bash
set -eu
umask 077
exec python3 "$(dirname -- "$0")/run_local_9b.py"
