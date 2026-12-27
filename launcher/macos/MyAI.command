#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SESSION_ID="$(date -u +%Y-%m-%dT%H-%M-%SZ)-$(od -An -N4 -tx1 /dev/urandom 2>/dev/null | tr -d ' \n')"
LOG_ROOT="${MYAI_LOG_ROOT:-$ROOT/logs}"
SESSION="$LOG_ROOT/$SESSION_ID"
mkdir -p "$SESSION"
LOG="$SESSION/launcher.log"
log() { printf '%s\n' "$*" >> "$LOG"; printf '%s\n' "$*"; }
fail() { log "error=$1"; printf '{"code":"%s"}\n' "$1" > "$SESSION/error.json"; exit 1; }

ENV_MIN_DRAM="${MYAI_MIN_DRAM_GB:-}"
ENV_MIN_VRAM="${MYAI_MIN_VRAM_GB:-}"
ENV_KV="${MYAI_KV_CACHE_TYPE:-}"
if [ -f "$ROOT/config/runtime.env" ]; then
  . "$ROOT/config/runtime.env"
fi
: "${MYAI_MODEL_FILENAME:?missing runtime.env}"
MODEL="$ROOT/models/$MYAI_MODEL_FILENAME"
ALIAS="${MYAI_MODEL_ALIAS:-myai-ornith-9b-q4}"
MIN_DRAM="${ENV_MIN_DRAM:-${MYAI_MIN_DRAM_GB:-16}}"
MIN_VRAM="${ENV_MIN_VRAM:-${MYAI_MIN_VRAM_GB:-16}}"
KV_TYPE="${ENV_KV:-${MYAI_KV_CACHE_TYPE:-}}"
SPEC_TYPE="${MYAI_SPEC_TYPE:-}"
SPEC_N="${MYAI_SPEC_DRAFT_N_MAX:-3}"

find_one() { find "$1" -type f -name "$2" -print -quit 2>/dev/null; }
LLAMA="$(find_one "$ROOT/runtime/llama" llama-server)"
OPENCODE="$(find_one "$ROOT/runtime/opencode" opencode)"
[ -n "$LLAMA" ] || fail "LLAMA_MISSING"
[ -n "$OPENCODE" ] || fail "OPENCODE_MISSING"
[ -f "$MODEL" ] || fail "MODEL_MISSING"

unset http_proxy https_proxy HTTP_PROXY HTTPS_PROXY ALL_PROXY all_proxy
export NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost
export OPENCODE_DISABLE_AUTOUPDATE=1
export OPENCODE_DISABLE_MODELS_FETCH=1
export OPENCODE_DISABLE_LSP_DOWNLOAD=1
export OPENCODE_DISABLE_EXTERNAL_SKILLS=1

CORES="$(getconf _NPROCESSORS_ONLN 2>/dev/null || nproc 2>/dev/null || echo 1)"
THREADS="${MYAI_THREADS:-$(( CORES / 2 ))}"
[ "$THREADS" -lt 1 ] && THREADS=1
[ "$THREADS" -gt 16 ] && THREADS=16

if [ -r /proc/meminfo ]; then
  AVAIL_GB="$(awk '/MemAvailable:/{printf "%.2f", $2/1048576}' /proc/meminfo)"
else
  PAGE="$(sysctl -n hw.pagesize 2>/dev/null || echo 4096)"
  PAGES="$(vm_stat 2>/dev/null | awk '/Pages free|Pages inactive|Pages speculative/{gsub(/\./,"",$NF); s+=$NF} END{print s+0}')"
  AVAIL_GB="$(awk -v p="$PAGES" -v ps="$PAGE" 'BEGIN{printf "%.2f", p*ps/1073741824}')"
fi
[ -n "$AVAIL_GB" ] || AVAIL_GB=0
if awk -v a="$AVAIL_GB" -v m="$MIN_DRAM" 'BEGIN{exit !((a*0.75 < m) || (a < m))}'; then fail "INSUFFICIENT_DRAM"; fi

HAS_CUDA=0
if find "$ROOT/runtime/llama" -type f \( -name 'libggml-cuda.so*' -o -name 'ggml-cuda.dll' \) -print -quit 2>/dev/null | grep -q .; then HAS_CUDA=1; fi
NGL=0
GPU_INDEX=""
BEST_FREE=0
if [ "$HAS_CUDA" -eq 1 ]; then
  if [ "$(uname -s)" = "Linux" ]; then
    GLIBC="$(ldd --version 2>/dev/null | head -1 | grep -oE '[0-9]+\.[0-9]+$' || true)"
    if [ -n "$GLIBC" ] && ! awk -v v="$GLIBC" 'BEGIN{split(v,a,"."); exit !(a[1]>2 || (a[1]==2 && a[2]>=38))}'; then
      fail "CUDA_GLIBC_TOO_OLD"
    fi
  fi
  GPU_INFO="$(nvidia-smi --query-gpu=index,memory.free --format=csv,noheader,nounits 2>/dev/null || true)"
  while IFS=, read -r idx free; do
    idx="$(printf '%s' "$idx" | tr -d ' ')"
    free="$(printf '%s' "$free" | tr -d ' ')"
    case "$free" in ''|*[!0-9]*) continue;; esac
    if [ "$free" -gt "$BEST_FREE" ]; then BEST_FREE="$free"; GPU_INDEX="$idx"; fi
  done <<< "$GPU_INFO"
  if [ -n "$GPU_INDEX" ] && awk -v f="$BEST_FREE" -v m="$MIN_VRAM" 'BEGIN{exit !(f/1024 >= m)}'; then
    NGL=-1
    export CUDA_VISIBLE_DEVICES="$GPU_INDEX"
  else
    fail "CUDA_UNAVAILABLE"
  fi
fi

cat > "$SESSION/hardware.json" <<EOF
{
  "os": {"system": "$(uname -s)", "machine": "$(uname -m)"},
  "cpu": {"logical_cores": $CORES},
  "dram_available_gb": $AVAIL_GB,
  "gpu": {"selected_index": ${GPU_INDEX:-null}, "free_vram_gb": $(awk -v f="$BEST_FREE" 'BEGIN{printf "%.2f", f/1024}')}
}
EOF
cat > "$SESSION/selection.json" <<EOF
{"model": "${MYAI_MODEL_NAME:-ornith-9b-q4}", "filename": "$MYAI_MODEL_FILENAME", "threads": $THREADS, "gpu_layers": $NGL}
EOF
cat > "$SESSION/versions.json" <<EOF
{"llama_cpp": "${MYAI_LLAMA_VERSION:-}", "opencode": "${MYAI_OPENCODE_VERSION:-}"}
EOF

PORT="${MYAI_PORT:-$(( 18000 + (RANDOM % 1000) ))}"
log "server_start"
LLAMA_LOG="$ROOT/runtime/llama-server.log"
LLAMA_CMD=("$LLAMA" -m "$MODEL" --alias "$ALIAS" -c 0 -np 1 -ngl "$NGL" -t "$THREADS")
if [ -n "$KV_TYPE" ] && [ "$KV_TYPE" != "f16" ]; then
  LLAMA_CMD+=(-ctk "$KV_TYPE" -ctv "$KV_TYPE")
fi
if [ -n "$SPEC_TYPE" ]; then
  LLAMA_CMD+=(--spec-type "$SPEC_TYPE" --spec-draft-n-max "$SPEC_N")
fi
LLAMA_CMD+=(--host 127.0.0.1 --port "$PORT")
"${LLAMA_CMD[@]}" >"$LLAMA_LOG" 2>&1 &
LLAMA_PID=$!
cleanup() {
  if [ -n "${LLAMA_PID:-}" ]; then
    if kill -0 "$LLAMA_PID" 2>/dev/null; then
      kill "$LLAMA_PID" 2>/dev/null || true
    fi
    rc=0
    wait "$LLAMA_PID" 2>/dev/null || rc=$?
    log "server_exit=$rc"
  fi
}
trap cleanup EXIT INT TERM

http_get() {
  if command -v curl >/dev/null 2>&1; then
    curl -fsS --max-time 2 "$1" 2>/dev/null && return 0
  fi
  if command -v wget >/dev/null 2>&1; then
    wget -qO- -T 2 -t 1 "$1" 2>/dev/null && return 0
  fi
  return 1
}

ready=0
deadline=$((SECONDS + 240))
while [ "$SECONDS" -lt "$deadline" ]; do
  if ! kill -0 "$LLAMA_PID" 2>/dev/null; then fail "LLAMA_EXITED"; fi
  if body="$(http_get "http://127.0.0.1:$PORT/health" 2>/dev/null)" && printf '%s' "$body" | grep -q '"status":"ok"'; then
    ready=1
    break
  fi
  sleep 1
done
[ "$ready" -eq 1 ] || fail "LLAMA_TIMEOUT"
log "server_ready"

props="$(http_get "http://127.0.0.1:$PORT/props" 2>/dev/null || true)"
context="$(printf '%s' "$props" | grep -oE '"n_ctx"[[:space:]]*:[[:space:]]*[0-9]+' | head -1 | grep -oE '[0-9]+' || true)"
[ -n "$context" ] || fail "CONTEXT_MISSING"
log "context_tokens=$context"

WORKSPACE="${MYAI_WORKSPACE:-$ROOT/workspace}"
HOME_DIR="${MYAI_HOME:-$ROOT/home}"
mkdir -p "$WORKSPACE" "$HOME_DIR/.config" "$HOME_DIR/.local/share" "$HOME_DIR/.cache" "$HOME_DIR/.local/state"
export HOME="$HOME_DIR"
export XDG_CONFIG_HOME="$HOME_DIR/.config"
export XDG_DATA_HOME="$HOME_DIR/.local/share"
export XDG_CACHE_HOME="$HOME_DIR/.cache"
export XDG_STATE_HOME="$HOME_DIR/.local/state"

OUTPUT_LIMIT=$(( context / 4 < 4096 ? context / 4 : 4096 ))
cat > "$WORKSPACE/opencode.json" <<EOF
{
  "\$schema": "https://opencode.ai/config.json",
  "provider": {
    "llama.cpp": {
      "npm": "@ai-sdk/openai-compatible",
      "name": "My AI local 9B",
      "options": {"baseURL": "http://127.0.0.1:$PORT/v1"},
      "models": {
        "$ALIAS": {
          "name": "Ornith 1.0 9B Q4_K_M",
          "limit": {"context": $context, "output": $OUTPUT_LIMIT}
        }
      }
    }
  },
  "model": "llama.cpp/$ALIAS",
  "small_model": "llama.cpp/$ALIAS",
  "enabled_providers": ["llama.cpp"],
  "permission": {"*": "ask", "read": "allow", "external_directory": "ask"}
}
EOF

if [ "${MYAI_CHECK:-0}" = "1" ]; then
  log "check_ok"
  exit 0
fi

log "opencode_start"
cd "$WORKSPACE"
export PWD="$WORKSPACE"
set +e
"$OPENCODE"
rc=$?
set -e
log "opencode_exit=$rc"
exit "$rc"
