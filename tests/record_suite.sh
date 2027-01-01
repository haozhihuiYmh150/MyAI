#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
out=$(mktemp -d "$PWD/videos.XXXXXXXX")
echo "results=$out"
status=0
for task in redis_get_callchain retail_sales_analysis; do
  limit=1500
  if [[ $task == redis_get_callchain ]]; then limit=900; fi
  echo "$(date -Is) START $task hard_limit=$limit"
  # Keep the last three minutes for closing Chromium, sampling metrics and encoding.
  rc=0
  timeout -k 10 "$limit" python3 -u tests/record_demo.py --package "$1" --output "$out" \
    --case "$task" --timeout "$((limit-180))" >"$out/$task.log" 2>&1 || rc=$?
  if (( rc != 0 )); then status=1; fi
  echo "$(date -Is) END $task exit=$rc"
done
echo "DONE exit=$status"
exit "$status"
