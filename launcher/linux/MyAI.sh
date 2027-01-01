#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TMP_DIR="${MYAI_TMP_DIR:-$ROOT/.myai/tmp}"
mkdir -p "$TMP_DIR"
export TMPDIR="$TMP_DIR" TEMP="$TMP_DIR" TMP="$TMP_DIR"
SESSION_ID="$(date -u +%Y-%m-%dT%H-%M-%SZ)-$(od -An -N4 -tx1 /dev/urandom 2>/dev/null | tr -d ' \n')"
LOG_ROOT="${MYAI_LOG_ROOT:-$ROOT/logs}"
SESSION="$LOG_ROOT/$SESSION_ID"
mkdir -p "$SESSION"
LOG="$SESSION/launcher.log"
log() { printf '%s\n' "$*" >> "$LOG"; printf '%s\n' "$*"; }
fail() { log "error=$1"; printf '{"code":"%s"}\n' "$1" > "$SESSION/error.json"; exit 1; }
now_ms() {
  local ns
  ns="$(date +%s%N 2>/dev/null || true)"
  case "$ns" in
    ''|*[!0-9]*) printf '%s\n' "$(( $(date +%s) * 1000 ))" ;;
    *) printf '%s\n' "$(( ns / 1000000 ))" ;;
  esac
}

LAUNCH_START_MS="$(now_ms)"
ENV_MIN_DRAM="${MYAI_MIN_DRAM_GB:-}"
ENV_CPU_MIN_DRAM="${MYAI_CPU_MIN_DRAM_GB:-}"
ENV_MIN_VRAM="${MYAI_MIN_VRAM_GB:-}"
ENV_KV="${MYAI_KV_CACHE_TYPE:-}"
ENV_FILE="$ROOT/runtime.env"
[ -f "$ENV_FILE" ] || ENV_FILE="$ROOT/config/runtime.env"
if [ -f "$ENV_FILE" ]; then
  . "$ENV_FILE"
fi
WORKSPACE_FILE="$ROOT/config/workspace"

workspace_read_config() {
  [ -f "$WORKSPACE_FILE" ] || return 1
  local line
  while IFS= read -r line || [ -n "$line" ]; do
    line="${line%$'\r'}"
    line="${line#"${line%%[![:space:]]*}"}"
    line="${line%"${line##*[![:space:]]}"}"
    case "$line" in ''|'#'*) continue;; esac
    printf '%s\n' "$line"
    return 0
  done < "$WORKSPACE_FILE"
  return 1
}

workspace_resolve() {
  local path="$1"
  case "$path" in
    '~') path="$HOME" ;;
    '~/'*) path="$HOME/${path#'~/'}" ;;
  esac
  case "$path" in
    /*) ;;
    *) path="$ROOT/$path" ;;
  esac
  printf '%s\n' "$path"
}

workspace_save() {
  mkdir -p "$ROOT/config"
  printf '%s\n' "$1" > "$WORKSPACE_FILE"
}

workspace_pick() {
  local selected=""
  if [ -z "${DISPLAY:-}" ] && [ -z "${WAYLAND_DISPLAY:-}" ]; then
    return 20
  fi
  if command -v zenity >/dev/null 2>&1; then
    if selected="$(zenity --file-selection --directory --title="选择 MyAI 工作区" --filename="$HOME/" 2>/dev/null)" && [ -n "$selected" ]; then
      printf '%s\n' "$selected"
      return 0
    fi
    return 10
  fi
  if command -v kdialog >/dev/null 2>&1; then
    if selected="$(kdialog --getexistingdirectory "$HOME" --title "选择 MyAI 工作区" 2>/dev/null)" && [ -n "$selected" ]; then
      printf '%s\n' "$selected"
      return 0
    fi
    return 10
  fi
  if command -v yad >/dev/null 2>&1; then
    if selected="$(yad --file --directory --title="选择 MyAI 工作区" --filename="$HOME/" 2>/dev/null)" && [ -n "$selected" ]; then
      printf '%s\n' "$selected"
      return 0
    fi
    return 10
  fi
  return 20
}

if [ "${MYAI_PICK_WORKSPACE:-0}" = "1" ]; then
  pick_rc=0
  picked="$(workspace_pick)" || pick_rc=$?
  if [ "$pick_rc" -eq 0 ] && [ -n "$picked" ]; then
    picked="$(workspace_resolve "$picked")"
    [ -d "$picked" ] || fail "WORKSPACE_NOT_FOUND"
    workspace_save "$picked" || fail "WORKSPACE_SAVE_FAILED"
    log "workspace_saved"
    exit 0
  fi
  if [ "$pick_rc" -eq 10 ]; then
    log "workspace_picker_cancelled"
    exit 0
  fi
  fail "WORKSPACE_PICKER_UNAVAILABLE"
fi

WORKSPACE_SOURCE="default"
WORKSPACE="$ROOT/workspace"
if [ -n "${MYAI_WORKSPACE:-}" ]; then
  WORKSPACE="$(workspace_resolve "$MYAI_WORKSPACE")"
  WORKSPACE_SOURCE="env"
elif workspace_config="$(workspace_read_config)"; then
  WORKSPACE="$(workspace_resolve "$workspace_config")"
  WORKSPACE_SOURCE="config"
fi
: "${MYAI_MODEL_FILENAME:?missing runtime.env}"
ALIAS="${MYAI_MODEL_ALIAS:-myai-ornith-9b-q4}"
MIN_DRAM="${ENV_MIN_DRAM:-${MYAI_MIN_DRAM_GB:-16}}"
CPU_MIN_DRAM="${ENV_CPU_MIN_DRAM:-${MYAI_CPU_MIN_DRAM_GB:-${ENV_MIN_DRAM:-$MIN_DRAM}}}"
MIN_VRAM="${ENV_MIN_VRAM:-${MYAI_MIN_VRAM_GB:-8}}"
KV_TYPE="${ENV_KV:-${MYAI_KV_CACHE_TYPE:-}}"
SPEC_TYPE="${MYAI_SPEC_TYPE:-}"
SPEC_N="${MYAI_SPEC_DRAFT_N_MAX:-3}"

find_one() { find "$1" -type f -name "$2" -print -quit 2>/dev/null; }

if [ -d "$ROOT/runtime/llama" ] && [ -d "$ROOT/runtime/opencode" ] && [ -d "$ROOT/runtime/rg" ]; then
  RUNTIME_ROOT="$ROOT"
else
  : "${MYAI_RUNTIME_ARCHIVE:?missing runtime archive config}"
  : "${MYAI_RUNTIME_ID:?missing runtime id}"
  if [ -n "${MYAI_RUNTIME_DIR:-}" ]; then
    RUNTIME_BASE="$MYAI_RUNTIME_DIR"
  else
    RUNTIME_BASE="$ROOT/.myai/runtime"
  fi
  RUNTIME_CACHE="$RUNTIME_BASE/$MYAI_RUNTIME_ID"
  if [ ! -f "$RUNTIME_CACHE/.ready" ]; then
    RUNTIME_EXTRACT_START_MS="$(now_ms)"
    ARCHIVE="$ROOT/$MYAI_RUNTIME_ARCHIVE"
    [ -f "$ARCHIVE" ] || fail "RUNTIME_ARCHIVE_MISSING"
    if [ -n "${MYAI_RUNTIME_SHA256:-}" ]; then
      if command -v sha256sum >/dev/null 2>&1; then
        actual_sha="$(sha256sum "$ARCHIVE" | awk '{print $1}')"
      elif command -v shasum >/dev/null 2>&1; then
        actual_sha="$(shasum -a 256 "$ARCHIVE" | awk '{print $1}')"
      else
        fail "SHA256_UNAVAILABLE"
      fi
      [ "$actual_sha" = "$MYAI_RUNTIME_SHA256" ] || fail "RUNTIME_SHA256_MISMATCH"
    fi
    mkdir -p "$RUNTIME_BASE"
    tmp_runtime="$(mktemp -d "$RUNTIME_BASE/.tmp.XXXXXX")"
    if ! tar -xzf "$ARCHIVE" -C "$tmp_runtime" 2>/dev/null; then
      rm -rf "$tmp_runtime"
      fail "RUNTIME_EXTRACT_FAILED"
    fi
    if [ ! -d "$tmp_runtime/runtime/opencode" ] || [ ! -d "$tmp_runtime/runtime/rg" ]; then
      rm -rf "$tmp_runtime"
      fail "RUNTIME_EXTRACT_FAILED"
    fi
    if [ ! -d "$tmp_runtime/runtime/llama-cpu" ] && [ ! -d "$tmp_runtime/runtime/llama-cuda" ] && [ ! -d "$tmp_runtime/runtime/llama-metal" ] && [ ! -d "$tmp_runtime/runtime/llama" ]; then
      rm -rf "$tmp_runtime"
      fail "RUNTIME_EXTRACT_FAILED"
    fi
    touch "$tmp_runtime/.ready"
    rm -rf "$RUNTIME_CACHE"
    mv "$tmp_runtime" "$RUNTIME_CACHE"
    log "runtime_extracted"
    log "bench_runtime_extract_ms=$(( $(now_ms) - RUNTIME_EXTRACT_START_MS ))"
  fi
  RUNTIME_ROOT="$RUNTIME_CACHE"
fi

if [ -f "$ROOT/$MYAI_MODEL_FILENAME" ]; then
  MODEL_ROOT="$ROOT"
else
  MODEL_ROOT="$ROOT/models"
fi
MODEL="$MODEL_ROOT/$MYAI_MODEL_FILENAME"
[ -f "$MODEL" ] || fail "MODEL_MISSING"
if [ -n "${MYAI_MODEL_SHARDS:-}" ]; then
  IFS=',' read -r -a MODEL_SHARDS <<< "$MYAI_MODEL_SHARDS"
  for shard in "${MODEL_SHARDS[@]}"; do
    [ -f "$MODEL_ROOT/$shard" ] || fail "MODEL_MISSING"
  done
fi
DRAFT_MODEL=""
if [ -n "${MYAI_SPEC_DRAFT_MODEL:-}" ] && [ -z "${MYAI_DFLASH_FILE:-}" ]; then
  DRAFT_MODEL="$MODEL_ROOT/$MYAI_SPEC_DRAFT_MODEL"
  [ -f "$DRAFT_MODEL" ] || fail "DRAFT_MODEL_MISSING"
fi

LLAMA_CPU="$(find_one "$RUNTIME_ROOT/runtime/llama-cpu" llama-server)"
LLAMA_GPU="$(find_one "$RUNTIME_ROOT/runtime/llama-cuda" llama-server)"
if [ "$(uname -s)" = "Darwin" ]; then
  METAL="$(find_one "$RUNTIME_ROOT/runtime/llama-metal" llama-server)"
  if [ -n "$METAL" ]; then
    LLAMA_GPU="$METAL"
    LLAMA_CPU="$METAL"
  fi
fi
if [ -z "$LLAMA_CPU" ] && [ -z "$LLAMA_GPU" ]; then
  LEGACY="$(find_one "$RUNTIME_ROOT/runtime/llama" llama-server)"
  if [ -n "$LEGACY" ]; then
    LLAMA_CPU="$LEGACY"
    if find "$RUNTIME_ROOT/runtime/llama" -type f \( -name 'libggml-cuda.so*' -o -name 'ggml-cuda.dll' \) -print -quit 2>/dev/null | grep -q .; then
      LLAMA_GPU="$LEGACY"
    fi
  fi
fi
[ -n "$LLAMA_CPU" ] || [ -n "$LLAMA_GPU" ] || fail "LLAMA_MISSING"
[ -n "$LLAMA_CPU" ] || LLAMA_CPU="$LLAMA_GPU"
OPENCODE="$(find_one "$RUNTIME_ROOT/runtime/opencode" opencode)"
RG="$(find_one "$RUNTIME_ROOT/runtime/rg" rg)"
[ -n "$OPENCODE" ] || fail "OPENCODE_MISSING"
[ -n "$RG" ] || fail "RIPGREP_MISSING"

unset http_proxy https_proxy HTTP_PROXY HTTPS_PROXY ALL_PROXY all_proxy
export NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost
RG_DIR="${RG%/*}"
export PATH="$RG_DIR:$PATH"
OFFICE_PYTHON_ROOT="$RUNTIME_ROOT/runtime/office-python/python"
OFFICE_PYTHON_BIN="$OFFICE_PYTHON_ROOT/bin"
if [ -x "$OFFICE_PYTHON_BIN/python3" ] && [ -d "$OFFICE_PYTHON_ROOT/lib/python3.12/site-packages/openpyxl" ] && [ -d "$OFFICE_PYTHON_ROOT/lib/python3.12/site-packages/docx" ]; then
  OFFICE_PYTHON="$OFFICE_PYTHON_BIN/python3"
  export PATH="$OFFICE_PYTHON_BIN:$PATH"
  export PYTHONUTF8=1 PYTHONIOENCODING=utf-8 PYTHONNOUSERSITE=1
  log "office_python_ready"
else
  OFFICE_PYTHON=""
  log "office_python_unavailable"
fi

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
if awk -v a="$AVAIL_GB" -v m="$CPU_MIN_DRAM" 'BEGIN{exit !(a < m)}'; then fail "INSUFFICIENT_DRAM"; fi

GPU_MODE=""
GPU_INDEX=""
BEST_FREE=0
GPU_TOTAL=0
GPU_NAME=""
GPU_FREE=0
if [ -n "$LLAMA_GPU" ]; then
  if [ "$(uname -s)" = "Darwin" ]; then
    GPU_MODE="metal"
  else
    HAS_CUDA=0
    if find "$(dirname "$LLAMA_GPU")" -type f \( -name 'libggml-cuda.so*' -o -name 'ggml-cuda.dll' \) -print -quit 2>/dev/null | grep -q .; then HAS_CUDA=1; fi
    if [ "$HAS_CUDA" -eq 1 ]; then
      CUDA_OK=1
      if [ "$(uname -s)" = "Linux" ]; then
        GLIBC="$(ldd --version 2>/dev/null | head -1 | grep -oE '[0-9]+\.[0-9]+$' || true)"
        if [ -n "$GLIBC" ] && ! awk -v v="$GLIBC" 'BEGIN{split(v,a,"."); exit !(a[1]>2 || (a[1]==2 && a[2]>=35))}'; then
          CUDA_OK=0
        fi
      fi
      if [ "$CUDA_OK" -eq 1 ]; then
        GPU_INFO="$(nvidia-smi --query-gpu=index,memory.free,memory.total,name --format=csv,noheader,nounits 2>/dev/null || true)"
        while IFS=, read -r idx free total name; do
          idx="$(printf '%s' "$idx" | tr -d ' ')"
          free="$(printf '%s' "$free" | tr -d ' ')"
          case "$free" in ''|*[!0-9]*) continue;; esac
          if [ -z "$GPU_INDEX" ] || [ "$free" -gt "$BEST_FREE" ]; then
            GPU_NAME="${name# }"; GPU_FREE="$free"
            BEST_FREE="$free"; GPU_INDEX="$idx"; GPU_TOTAL="${total// /}"
            case "$GPU_TOTAL" in ''|*[!0-9]*) GPU_TOTAL=0;; esac
          fi
        done <<< "$GPU_INFO"
        if [ -n "$GPU_INDEX" ] && awk -v f="$BEST_FREE" -v m="$MIN_VRAM" 'BEGIN{exit !(f/1024 >= m)}'; then
          GPU_MODE="cuda"
        fi
      fi
      if [ "$GPU_MODE" != "cuda" ]; then
        GPU_INDEX=""
        BEST_FREE=0
        log "cuda_unavailable"
      fi
    fi
  fi
fi

CONTEXT_SCRIPT="$ROOT/myai_context.py"
MODEL_CONTEXT_MAX="${MYAI_MODEL_CONTEXT:-}"
CONTEXT_PY="${OFFICE_PYTHON:-}"
if [ -z "$CONTEXT_PY" ]; then
  CONTEXT_PY="$(command -v python3 2>/dev/null || true)"
fi
CONTEXT_OVERRIDE=""
if [ -n "${MYAI_CONTEXT:-}" ] && [ "${MYAI_CONTEXT:-0}" != "0" ]; then
  if [ -n "$CONTEXT_PY" ] && [ -f "$CONTEXT_SCRIPT" ]; then
    CONTEXT_OVERRIDE="$("$CONTEXT_PY" "$CONTEXT_SCRIPT" --model "$MODEL" --override "$MYAI_CONTEXT" 2>/dev/null || true)"
  fi
  case "$CONTEXT_OVERRIDE" in ''|*[!0-9]*) CONTEXT_OVERRIDE="" ;; esac
  if [ -z "$CONTEXT_OVERRIDE" ] && [ -n "$MODEL_CONTEXT_MAX" ]; then
    target="$MYAI_CONTEXT"
    case "$target" in
      *k|*K) target=$(( ${target%[kK]} * 1024 )) ;;
      *m|*M) target=$(( ${target%[mM]} * 1048576 )) ;;
    esac
    CONTEXT_OVERRIDE="$(awk -v t="$target" -v m="$MODEL_CONTEXT_MAX" 'BEGIN{t=t+0; m=m+0; if(t>m) t=m; if(t>0) printf "%d\n", t}')"
  fi
  [ -n "$CONTEXT_OVERRIDE" ] || fail "CONTEXT_SELECTION_FAILED"
fi
DFLASH_CONTEXT=0
if [ -n "${MYAI_DFLASH_FILE:-}" ]; then
  SPEC_TYPE=draft-mtp
  SPEC_N=3
  interactive=0
  if [ -z "${MYAI_CHECK:-}${CI:-}${MYAI_WORKSPACE:-}" ] && [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then interactive=1; fi
  if [ -n "$OFFICE_PYTHON" ] && [ -f "$RUNTIME_ROOT/runtime/myai_startup.py" ]; then
    rc=0
    DFLASH_CONTEXT="$("$OFFICE_PYTHON" -I "$RUNTIME_ROOT/runtime/myai_startup.py" "$ROOT" "$WORKSPACE" \
      "$MODEL_ROOT/$MYAI_DFLASH_FILE" "$MYAI_DFLASH_SHA256" "$GPU_TOTAL" "$BEST_FREE" "${CONTEXT_OVERRIDE:-0}" "$interactive" \
      "--gpu-name=$GPU_NAME" "--gpu-free=$GPU_FREE" "--threads=$THREADS")" || rc=$?
    if [ "$rc" -eq 10 ]; then log 'startup_cancelled'; exit 0; fi
    if [ "$rc" -ne 0 ] || ! [[ "$DFLASH_CONTEXT" =~ ^[0-9]+$ ]]; then fail STARTUP_SELECTION_FAILED; fi
    if [ "$interactive" = 1 ] && workspace_config="$(workspace_read_config)"; then
      WORKSPACE="$(workspace_resolve "$workspace_config")"
      WORKSPACE_SOURCE=config
    fi
  fi
fi
if [ "$WORKSPACE_SOURCE" != default ]; then [ -d "$WORKSPACE" ] || fail WORKSPACE_NOT_FOUND; fi
log "workspace_source=$WORKSPACE_SOURCE"
log "model_context_max=${MODEL_CONTEXT_MAX:-unknown}"
log "context_mode=$([ -n "$CONTEXT_OVERRIDE" ] && printf override || printf auto)"
log "context_override=${CONTEXT_OVERRIDE:-auto}"

cat > "$SESSION/hardware.json" <<EOF
{
  "os": {"system": "$(uname -s)", "machine": "$(uname -m)"},
  "cpu": {"logical_cores": $CORES},
  "dram_available_gb": $AVAIL_GB,
  "gpu": {"selected_index": ${GPU_INDEX:-null}, "free_vram_gb": $(awk -v f="$BEST_FREE" 'BEGIN{printf "%.2f", f/1024}')}
}
EOF
NGL_REPORT=0
[ -n "$GPU_MODE" ] && NGL_REPORT=-1
ACTUAL_BACKEND="${GPU_MODE:-cpu}"
ACTUAL_NGL_REPORT="$NGL_REPORT"
cat > "$SESSION/selection.json" <<EOF
{"model": "${MYAI_MODEL_NAME:-ornith-9b-q4}", "filename": "$MYAI_MODEL_FILENAME", "threads": $THREADS, "gpu_layers": $NGL_REPORT, "backend": "${GPU_MODE:-cpu}"}
EOF
cat > "$SESSION/versions.json" <<EOF
{"llama_cpp": "${MYAI_LLAMA_VERSION:-}", "opencode": "${MYAI_OPENCODE_VERSION:-}", "ripgrep": "${MYAI_RIPGREP_VERSION:-}"}
EOF

PORT="${MYAI_PORT:-$(( 18000 + (RANDOM % 1000) ))}"
LLAMA_PID=""
WEB_PID=""
WEB_URL=""
LLAMA_LOG="$RUNTIME_ROOT/llama-server.log"

http_get() {
  if command -v curl >/dev/null 2>&1; then
    curl -fsS --max-time 2 "$1" 2>/dev/null && return 0
  fi
  if command -v wget >/dev/null 2>&1; then
    wget -qO- -T 2 -t 1 "$1" 2>/dev/null && return 0
  fi
  return 1
}

set_llama_lib_path() {
  local llama="$1"
  local dir="${llama%/*}"
  if [ "$(uname -s)" = "Darwin" ]; then
    export DYLD_LIBRARY_PATH="$dir${DYLD_LIBRARY_PATH:+:$DYLD_LIBRARY_PATH}"
  else
    local dirs="$dir"
    local extra
    while IFS= read -r extra; do
      [ -n "$extra" ] && dirs="$extra:$dirs"
    done < <(find "$dir" -type f \( -name 'libcudart.so*' -o -name 'libggml*.so*' -o -name 'libllama*.so*' \) -exec dirname {} \; 2>/dev/null | sort -u)
    export LD_LIBRARY_PATH="$dirs${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
  fi
}

start_llama() {
  local backend="$1"
  local llama="$2"
  local ngl="$3"
  local fit="$4"
  local timeout="$5"
  local context="$6"
  set_llama_lib_path "$llama"
  local cmd=("$llama" -m "$MODEL" --alias "$ALIAS" -np 1 -ngl "$ngl" --fit "$fit" -t "$THREADS")
  [ -z "$context" ] || cmd+=(-c "$context")
  if [ -n "$KV_TYPE" ] && [ "$KV_TYPE" != "f16" ]; then
    cmd+=(-ctk "$KV_TYPE" -ctv "$KV_TYPE")
  fi
  if [ -n "$SPEC_TYPE" ]; then
    cmd+=(--spec-type "$SPEC_TYPE" --spec-draft-n-max "$SPEC_N")
  fi
  if [ -n "$DRAFT_MODEL" ]; then
    cmd+=(--spec-draft-model "$DRAFT_MODEL")
    if [ "$DFLASH_CONTEXT" -gt 0 ]; then cmd+=(--spec-draft-ngl 99); fi
  fi
  cmd+=(--log-jsonl --log-timestamps --metrics --host 127.0.0.1 --port "$PORT")
  "${cmd[@]}" >"$LLAMA_LOG" 2>&1 &
  LLAMA_PID=$!
  local ready=0 deadline=$((SECONDS + timeout))
  while [ "$SECONDS" -lt "$deadline" ]; do
    if ! kill -0 "$LLAMA_PID" 2>/dev/null; then break; fi
    if body="$(http_get "http://127.0.0.1:$PORT/health" 2>/dev/null)" && printf '%s' "$body" | grep -q '"status":"ok"'; then
      ready=1
      break
    fi
    sleep 1
  done
  if [ "$ready" -ne 1 ]; then
    if kill -0 "$LLAMA_PID" 2>/dev/null; then kill "$LLAMA_PID" 2>/dev/null || true; fi
    wait "$LLAMA_PID" 2>/dev/null || true
    LLAMA_PID=""
    return 1
  fi
  return 0
}

stop_web_ui() {
  if [ -n "${WEB_PID:-}" ]; then
    if kill -0 "$WEB_PID" 2>/dev/null; then
      kill "$WEB_PID" 2>/dev/null || true
      local tries=0
      while kill -0 "$WEB_PID" 2>/dev/null && [ "$tries" -lt 50 ]; do
        sleep 0.1 2>/dev/null || sleep 1
        tries=$((tries + 1))
      done
      if kill -0 "$WEB_PID" 2>/dev/null; then
        kill -9 "$WEB_PID" 2>/dev/null || true
      fi
    fi
    wait "$WEB_PID" 2>/dev/null || true
    WEB_PID=""
  fi
}

start_web_ui() {
  local port="${MYAI_WEB_PORT:-$(( 19000 + (RANDOM % 1000) ))}"
  local timeout="${MYAI_WEB_START_TIMEOUT:-30}"
  local web_log="$SESSION/opencode-web.log"
  local started
  started="$(now_ms)"
  cd "$WORKSPACE"
  export PWD="$WORKSPACE"
  "$OPENCODE" web --pure --hostname 127.0.0.1 --port "$port" >"$web_log" 2>&1 &
  WEB_PID=$!
  local ready=0 deadline=$((SECONDS + timeout))
  while [ "$SECONDS" -lt "$deadline" ]; do
    if ! kill -0 "$WEB_PID" 2>/dev/null; then break; fi
    if body="$(http_get "http://127.0.0.1:$port/")" && printf '%s' "$body" | grep -qiE '<html|<!doctype html'; then
      ready=1
      break
    fi
    sleep 0.5 2>/dev/null || sleep 1
  done
  if [ "$ready" -ne 1 ]; then
    log "web_ui_failed"
    stop_web_ui
    return 1
  fi
  WEB_URL="http://127.0.0.1:$port/"
  log "web_ui_ready"
  log "bench_web_ready_ms=$(( $(now_ms) - started ))"
  printf 'MyAI Web UI: %s\n' "$WEB_URL"
  return 0
}

run_web_ui() {
  start_web_ui || return 1
  log "ui_mode=web"
  local rc=0
  wait "$WEB_PID" 2>/dev/null || rc=$?
  WEB_PID=""
  log "web_ui_exit=$rc"
  return 0
}

run_cli_ui() {
  log "ui_mode=cli"
  log "opencode_start"
  local rc=0
  set +e
  "$OPENCODE"
  rc=$?
  set -e
  log "opencode_exit=$rc"
  return "$rc"
}

AGENT_WORKSPACE=""
cleanup() {
  if [ -n "${WEB_PID:-}" ]; then
    stop_web_ui
  fi
  if [ -n "${LLAMA_PID:-}" ]; then
    if kill -0 "$LLAMA_PID" 2>/dev/null; then
      kill "$LLAMA_PID" 2>/dev/null || true
    fi
    rc=0
    wait "$LLAMA_PID" 2>/dev/null || rc=$?
    log "server_exit=$rc"
  fi
  if [ -n "$AGENT_WORKSPACE" ]; then
    rm -f -- "$AGENT_WORKSPACE/myai-read-check.txt" "$AGENT_WORKSPACE/myai-rg-check.txt"
    rmdir -- "$AGENT_WORKSPACE" 2>/dev/null || log "agent_workspace_not_empty"
  fi
}
trap cleanup EXIT
trap 'exit 130' INT TERM

SERVER_START_MS="$(now_ms)"
log "server_start"
if [ -n "$GPU_MODE" ]; then
  if [ "$GPU_MODE" = "cuda" ]; then export CUDA_VISIBLE_DEVICES="$GPU_INDEX"; fi
  if [ "$GPU_MODE" = cuda ] && [ "$DFLASH_CONTEXT" -gt 0 ]; then
    SPEC_TYPE=draft-dflash
    SPEC_N=8
    DRAFT_MODEL="$MODEL_ROOT/$MYAI_DFLASH_FILE"
    if ! start_llama cuda "$LLAMA_GPU" 99 off 120 "$DFLASH_CONTEXT"; then
      log 'dflash_start_failed_fallback_mtp'
      SPEC_TYPE=draft-mtp
      SPEC_N=3
      DRAFT_MODEL=""
      DFLASH_CONTEXT=0
    fi
  fi
  if [ -z "$LLAMA_PID" ] && ! start_llama "$GPU_MODE" "$LLAMA_GPU" "auto" "on" 120 "$CONTEXT_OVERRIDE"; then
    log "gpu_start_failed"
    unset CUDA_VISIBLE_DEVICES || true
    ACTUAL_BACKEND="cpu"
    ACTUAL_NGL_REPORT=0
    if ! start_llama "cpu" "$LLAMA_CPU" "0" "on" 240 "$CONTEXT_OVERRIDE"; then fail "LLAMA_START_FAILED"; fi
  fi
else
  if ! start_llama "cpu" "$LLAMA_CPU" "0" "on" 240 "$CONTEXT_OVERRIDE"; then fail "LLAMA_START_FAILED"; fi
fi
log "spec_type=$SPEC_TYPE"
log "server_ready"
log "bench_server_ready_ms=$(( $(now_ms) - SERVER_START_MS ))"
cat > "$SESSION/selection.json" <<EOF
{"model": "${MYAI_MODEL_NAME:-ornith-9b-q4}", "filename": "$MYAI_MODEL_FILENAME", "threads": $THREADS, "gpu_layers": $ACTUAL_NGL_REPORT, "backend": "$ACTUAL_BACKEND"}
EOF
log "backend=$ACTUAL_BACKEND"

props="$(http_get "http://127.0.0.1:$PORT/props" 2>/dev/null || true)"
context="$(printf '%s' "$props" | grep -oE '"n_ctx"[[:space:]]*:[[:space:]]*[0-9]+' | head -1 | grep -oE '[0-9]+' || true)"
[ -n "$context" ] || fail "CONTEXT_MISSING"
log "context_tokens=$context"

HOME_DIR="${MYAI_HOME:-$ROOT/home}"
mkdir -p "$WORKSPACE" "$HOME_DIR/.config" "$HOME_DIR/.local/share" "$HOME_DIR/.cache" "$HOME_DIR/.local/state"
export HOME="$HOME_DIR"
export XDG_CONFIG_HOME="$HOME_DIR/.config"
export XDG_DATA_HOME="$HOME_DIR/.local/share"
export XDG_CACHE_HOME="$HOME_DIR/.cache"
export XDG_STATE_HOME="$HOME_DIR/.local/state"

TS_SOURCE="$RUNTIME_ROOT/runtime/opentui/tree-sitter"
TS_CACHE="$XDG_DATA_HOME/opentui/tree-sitter"
TS_MARKER="$TS_CACHE/.myai-parsers-id"
if [ -d "$TS_SOURCE" ]; then
  ts_id="${MYAI_RUNTIME_ID:-$RUNTIME_ROOT}"
  ts_current="$(cat "$TS_MARKER" 2>/dev/null || true)"
  if [ "$ts_current" != "$ts_id" ]; then
    mkdir -p "$TS_CACHE/languages" "$TS_CACHE/queries"
    if cp -R "$TS_SOURCE/languages/." "$TS_CACHE/languages/" && cp -R "$TS_SOURCE/queries/." "$TS_CACHE/queries/"; then
      printf '%s\n' "$ts_id" > "$TS_MARKER"
      log "opentui_parsers_ready"
    else
      log "opentui_parsers_copy_failed"
    fi
  fi
fi

OUTPUT_LIMIT=$(( context / 4 < 4096 ? context / 4 : 4096 ))
OPENCODE_CONFIG_DIR="$HOME_DIR/.config/opencode"
OPENCODE_CONFIG_FILE="$OPENCODE_CONFIG_DIR/opencode.json"
mkdir -p "$OPENCODE_CONFIG_DIR"
cat > "$OPENCODE_CONFIG_FILE" <<EOF
{
  "\$schema": "https://opencode.ai/config.json",
  "provider": {
    "llama.cpp": {
      "npm": "@ai-sdk/openai-compatible",
      "name": "My AI local 9B",
      "options": {"baseURL": "http://127.0.0.1:$PORT/v1"},
      "models": {
        "$ALIAS": {
          "name": "MyAI-9B",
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
export OPENCODE_CONFIG="$OPENCODE_CONFIG_FILE"
export OPENCODE_DISABLE_PROJECT_CONFIG=1
if [ -f "$RUNTIME_ROOT/runtime/office-python/AGENTS.md" ]; then
  cp "$RUNTIME_ROOT/runtime/office-python/AGENTS.md" "$OPENCODE_CONFIG_DIR/AGENTS.md"
fi

log "bench_startup_to_opencode_ms=$(( $(now_ms) - LAUNCH_START_MS ))"
if [ "${MYAI_CHECK:-0}" = "office" ]; then
  [ -n "$OFFICE_PYTHON" ] || fail "OFFICE_PYTHON_MISSING"
  "$OFFICE_PYTHON" -c 'import openpyxl, docx, lxml, csv, json, sqlite3, sys; assert sys.version_info[:2] == (3, 12)' >/dev/null 2>&1 || fail "OFFICE_PYTHON_FAILED"
  python_on_path="$(command -v python3 2>/dev/null || true)"
  [ "$python_on_path" = "$OFFICE_PYTHON" ] || fail "OFFICE_PYTHON_PATH_FAILED"
  log "office_python_smoke_ok"
  log "check_ok"
  exit 0
fi
if [ "${MYAI_CHECK:-0}" = "web" ]; then
  start_web_ui || fail "OPENCODE_WEB_FAILED"
  log "opencode_web_ok"
  log "check_ok"
  exit 0
fi
if [ "${MYAI_CHECK:-0}" = "1" ]; then
  "$RG" --version >/dev/null 2>&1 || fail "RIPGREP_FAILED"
  log "ripgrep_ready"
  log "check_ok"
  exit 0
fi

if [ "${MYAI_CHECK:-0}" = "agent" ]; then
  "$RG" --version >/dev/null 2>&1 || fail "RIPGREP_FAILED"
  log "ripgrep_ready"
  AGENT_WORKSPACE="$(mktemp -d "$ROOT/myai-smoke.XXXXXXXX")" || fail "AGENT_WORKSPACE_FAILED"
  cd "$AGENT_WORKSPACE"
  printf 'hello, world!\n' > myai-read-check.txt
  printf 'alpha\nrg-needle-7c21\nomega\n' > myai-rg-check.txt
  log "opencode_agent_start"
  run_agent_check() {
    local tool="$1" prompt="$2" rc=0
    local -a args=(run --pure --auto --format json --model "llama.cpp/$ALIAS" --title "myai-smoke-$tool")
    log "agent_tool_start tool=$tool"
    if [ -n "${MYAI_DEBUG:-}" ]; then
      free -m >&2 || true
      "$OPENCODE" "${args[@]}" --print-logs --log-level DEBUG "$prompt" \
        > "$SESSION/opencode-$tool.stdout.log" 2> >(tee "$SESSION/opencode-$tool.stderr.log" >&2) || rc=$?
      output="$(<"$SESSION/opencode-$tool.stdout.log")"
    else
      output="$("$OPENCODE" "${args[@]}" "$prompt" 2>/dev/null)" || rc=$?
    fi
    log "agent_tool_result tool=$tool exit_code=$rc"
    return "$rc"
  }
  AGENT_READ_START_MS="$(now_ms)"
  run_agent_check read "Use the read tool to read myai-read-check.txt in the current directory. Then reply with exactly the file content and nothing else." || fail "OPENCODE_READ_FAILED"
  if ! printf '%s\n' "$output" | grep -E '"type"[[:space:]]*:[[:space:]]*"tool_use"' | grep -E '"tool"[[:space:]]*:[[:space:]]*"read"' | grep -E '"status"[[:space:]]*:[[:space:]]*"completed"' | grep -F 'hello, world!' >/dev/null; then
    fail "OPENCODE_READ_FAILED"
  fi
  log "opencode_read_ok"
  log "bench_opencode_read_ms=$(( $(now_ms) - AGENT_READ_START_MS ))"
  AGENT_GREP_START_MS="$(now_ms)"
  run_agent_check grep "Use the grep tool to search for rg-needle-7c21 in the current directory. Then reply with the matching file name and line text and nothing else." || fail "OPENCODE_RG_FAILED"
  if ! printf '%s\n' "$output" | grep -E '"type"[[:space:]]*:[[:space:]]*"tool_use"' | grep -E '"tool"[[:space:]]*:[[:space:]]*"grep"' | grep -E '"status"[[:space:]]*:[[:space:]]*"completed"' | grep -F 'rg-needle-7c21' >/dev/null; then
    fail "OPENCODE_RG_FAILED"
  fi
  log "opencode_rg_ok"
  log "bench_opencode_grep_ms=$(( $(now_ms) - AGENT_GREP_START_MS ))"
  log "check_ok"
  exit 0
fi

cd "$WORKSPACE"
export PWD="$WORKSPACE"
UI_MODE="${MYAI_UI:-auto}"
case "$UI_MODE" in
  cli)
    run_cli_ui
    exit $?
    ;;
  web)
    if ! run_web_ui; then fail "OPENCODE_WEB_FAILED"; fi
    exit 0
    ;;
  *)
    WEB_ATTEMPT=1
    if [ "$(uname -s)" = "Linux" ]; then
      if [ -z "${DISPLAY:-}" ] && [ -z "${WAYLAND_DISPLAY:-}" ]; then
        WEB_ATTEMPT=0
        log "web_ui_skipped_no_display"
      elif ! command -v xdg-open >/dev/null 2>&1; then
        WEB_ATTEMPT=0
        log "web_ui_skipped_no_opener"
      fi
    fi
    if [ "$WEB_ATTEMPT" -eq 1 ] && run_web_ui; then
      exit 0
    fi
    log "web_ui_fallback_cli"
    run_cli_ui
    exit $?
    ;;
esac
