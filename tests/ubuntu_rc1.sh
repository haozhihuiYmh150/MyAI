#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
pkg=$(realpath "$1")
out=$(mktemp -d "$PWD/acceptance.XXXXXXXX")
echo "results=$out"
trap 'echo "EXIT=$?"' EXIT
(
  cd "$pkg"
  echo '3b56ca97450378a4041bb0e7fa9d85dbee8827ff252e27db63a9277e8da787f8  SHA256SUMS' | sha256sum -c -
  sha256sum --check --strict SHA256SUMS
)
mkdir "$out/workspace"
export MYAI_WORKSPACE="$out/workspace" MYAI_HOME="$out/home" MYAI_LOG_ROOT="$out/logs"
export MYAI_RUNTIME_DIR="$pkg/.myai/runtime" MYAI_THREADS=8
unset MYAI_CONTEXT
nvidia-smi --query-gpu=name,driver_version,memory.free --format=csv
MYAI_CHECK=agent timeout -k 30 1800 bash "$pkg/MyAI.sh" | tee "$out/agent.log"
grep -qx 'backend=cuda' "$out/agent.log"
cp "$MYAI_RUNTIME_DIR"/*/llama-server.log "$out/agent-server.log"
MYAI_CHECK=1 MYAI_MIN_VRAM_GB=999 bash "$pkg/MyAI.sh" | tee "$out/cpu.log"
grep -qx 'backend=cpu' "$out/cpu.log"
for backend in gpu cpu; do
  python3 tests/benchmark.py --package "$pkg" --backend "$backend" --output "$out/$backend.json"
done
python3 - "$out/gpu.json" <<'PY'
import json, sys
with open(sys.argv[1]) as f:
    result = json.load(f)
if result['backend'] != 'gpu' or (result.get('vram_peak_gb') or 0) < 1:
    sys.exit('GPU offload unconfirmed')
PY
status=0
for task in redis_get_callchain retail_sales_analysis; do
  echo "$(date -Is) $task"
  seconds=1500
  if [[ $task == redis_get_callchain ]]; then seconds=900; fi
  if ! timeout -k 10 "$seconds" python3 -u tests/e2e_agent.py --package "$pkg" --backend gpu --case "$task" --runs 1 \
      --task-timeout "$((seconds-60))" --output "$out/$task.json" >"$out/$task.log" 2>&1; then
    echo "FAILED $task"
    status=1
  fi
done
exit "$status"
