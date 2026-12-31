#!/usr/bin/env bash
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

MIN_RAM_GB="${MYAI_PREFLIGHT_MIN_RAM_GB:-7}"
MIN_DISK_GB="${MYAI_PREFLIGHT_MIN_DISK_GB:-10}"
MIN_VRAM_GB="${MYAI_PREFLIGHT_MIN_VRAM_GB:-8}"
MIN_GLIBC="2.35"

REPORT=""
append() {
  REPORT="${REPORT}$1"$'\n'
}

printf_float() {
  awk -v v="$1" 'BEGIN { printf "%.2f", v }'
}

less_than() {
  awk -v a="$1" -v b="$2" 'BEGIN { exit !(a < b) }'
}

PASS=1
OS="$(uname -s 2>/dev/null || echo unknown)"
ARCH="$(uname -m 2>/dev/null || echo unknown)"
if [ "$OS" != "Linux" ] || [ "$ARCH" != "x86_64" ]; then
  PASS=0
  append "系统架构: ${OS} ${ARCH}    要求: Linux x86_64    FAIL"
else
  append "系统架构: ${OS} ${ARCH}    要求: Linux x86_64    PASS"
fi

CPU_NAME="unknown"
if [ -r /proc/cpuinfo ]; then
  CPU_NAME="$(awk -F: '/^model name|^Hardware/{gsub(/^[ \t]+/, "", $2); print $2; exit}' /proc/cpuinfo)"
  [ -n "$CPU_NAME" ] || CPU_NAME="unknown"
fi
CORES="$(getconf _NPROCESSORS_ONLN 2>/dev/null || nproc 2>/dev/null || echo 1)"
THREADS=$(( CORES / 2 ))
[ "$THREADS" -lt 1 ] && THREADS=1
[ "$THREADS" -gt 16 ] && THREADS=16
append "CPU: ${CPU_NAME}，${CORES} 个逻辑核（默认推理线程约 ${THREADS}）"

MEM_TOTAL="0.00"
MEM_AVAIL="0.00"
if [ -r /proc/meminfo ]; then
  MEM_TOTAL="$(awk '/^MemTotal:/{printf "%.2f", $2/1048576}' /proc/meminfo)"
  MEM_AVAIL="$(awk '/^MemAvailable:/{printf "%.2f", $2/1048576}' /proc/meminfo)"
fi
if less_than "$MEM_AVAIL" "$MIN_RAM_GB"; then
  PASS=0
  append "内存: 总容量 ${MEM_TOTAL} GiB，当前可用 ${MEM_AVAIL} GiB（要求可用 >= ${MIN_RAM_GB} GiB）FAIL"
else
  append "内存: 总容量 ${MEM_TOTAL} GiB，当前可用 ${MEM_AVAIL} GiB（要求可用 >= ${MIN_RAM_GB} GiB）PASS"
fi

DISK_TOTAL="$(df -Pk . 2>/dev/null | awk 'NR==2{printf "%.2f", $2/1048576}')"
DISK_AVAIL="$(df -Pk . 2>/dev/null | awk 'NR==2{printf "%.2f", $4/1048576}')"
[ -n "$DISK_TOTAL" ] || DISK_TOTAL="0.00"
[ -n "$DISK_AVAIL" ] || DISK_AVAIL="0.00"
if less_than "$DISK_AVAIL" "$MIN_DISK_GB"; then
  PASS=0
  append "磁盘（当前目录）: 总容量 ${DISK_TOTAL} GiB，当前可用 ${DISK_AVAIL} GiB（建议 >= ${MIN_DISK_GB} GiB）FAIL"
else
  append "磁盘（当前目录）: 总容量 ${DISK_TOTAL} GiB，当前可用 ${DISK_AVAIL} GiB（建议 >= ${MIN_DISK_GB} GiB）PASS"
fi

GPU_FOUND=0
GPU_NAME="未检测到 NVIDIA 显卡"
GPU_TOTAL_MB=0
GPU_FREE_MB=0
if command -v nvidia-smi >/dev/null 2>&1; then
  while IFS=, read -r idx name total free; do
    name="$(printf '%s' "${name:-}" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')"
    total="$(printf '%s' "${total:-}" | tr -d ' ')"
    free="$(printf '%s' "${free:-}" | tr -d ' ')"
    case "$free" in ''|*[!0-9.]*) continue;; esac
    case "$total" in ''|*[!0-9.]*) total=0;; esac
    if [ "$GPU_FOUND" -eq 0 ] || awk -v a="$free" -v b="$GPU_FREE_MB" 'BEGIN{exit !(a > b)}'; then
      GPU_FOUND=1
      GPU_NAME="$name"
      GPU_TOTAL_MB="$total"
      GPU_FREE_MB="$free"
    fi
  done <<< "$(nvidia-smi --query-gpu=index,name,memory.total,memory.free --format=csv,noheader,nounits 2>/dev/null || true)"
fi
GPU_FREE_GB="$(printf_float "$(awk -v m="${GPU_FREE_MB:-0}" 'BEGIN{print m/1024}')")"
GPU_TOTAL_GB="$(printf_float "$(awk -v m="${GPU_TOTAL_MB:-0}" 'BEGIN{print m/1024}')")"
GPU_OK=0
if [ "$GPU_FOUND" -eq 1 ]; then
  if ! less_than "$GPU_FREE_GB" "$MIN_VRAM_GB"; then
    GPU_OK=1
    append "NVIDIA GPU: ${GPU_NAME}，显存总容量 ${GPU_TOTAL_GB} GiB，当前空闲 ${GPU_FREE_GB} GiB（CUDA 门槛 >= ${MIN_VRAM_GB} GiB）PASS"
  else
    append "NVIDIA GPU: ${GPU_NAME}，显存总容量 ${GPU_TOTAL_GB} GiB，当前空闲 ${GPU_FREE_GB} GiB（CUDA 门槛 >= ${MIN_VRAM_GB} GiB）未达到，将回退 CPU"
  fi
else
  append "NVIDIA GPU: 未检测到 nvidia-smi 或显卡（可选；无 GPU 将使用 CPU）"
fi

GLIBC="$(ldd --version 2>/dev/null | head -n 1 | grep -oE '[0-9]+\.[0-9]+$' || true)"
GLIBC_OK=1
if [ -n "$GLIBC" ]; then
  if awk -v v="$GLIBC" 'BEGIN{split(v,a,"."); exit !(a[1]>2 || (a[1]==2 && a[2]>=35))}'; then
    append "Linux glibc: ${GLIBC}（CUDA 版本要求 >= ${MIN_GLIBC}，满足）PASS"
  else
    GLIBC_OK=0
    append "Linux glibc: ${GLIBC}（CUDA 版本要求 >= ${MIN_GLIBC}，不满足，将回退 CPU）"
  fi
else
  append "Linux glibc: 无法识别（不阻止启动；CUDA 兼容性未确认）"
fi

if [ "$PASS" -eq 0 ]; then
  CONCLUSION="不通过：先处理上面标记 FAIL 的项目，再下载完整包"
elif [ "$GPU_OK" -eq 1 ] && [ "$GLIBC_OK" -eq 1 ]; then
  CONCLUSION="通过（预计使用 NVIDIA GPU CUDA 加速）"
elif [ "$GPU_OK" -eq 1 ]; then
  CONCLUSION="通过（检测到 GPU，但 CUDA 环境不足，预计使用 CPU）"
elif [ "$GPU_FOUND" -eq 1 ]; then
  CONCLUSION="通过（显卡空闲显存不足 ${MIN_VRAM_GB} GiB，预计使用 CPU）"
else
  CONCLUSION="通过（未检测到可用 NVIDIA GPU，预计使用 CPU）"
fi
append "结论: $CONCLUSION"
append "说明: 这是启动前检查，不代表模型一定能加载，也不代表实际任务耗时。"
REPORT="${REPORT%$'\n'}"

printf '%s\n' "$REPORT" >&2

show_window() {
  [ -n "${MYAI_CHECK_ENV_NO_GUI:-}" ] && return 1
  if [ -z "${DISPLAY:-}" ] && [ -z "${WAYLAND_DISPLAY:-}" ]; then
    return 1
  fi
  local tmp title
  tmp="$(mktemp "$ROOT/.myai-check-env.XXXXXX" 2>/dev/null)" || return 1
  printf '%s\n' "$REPORT" > "$tmp"
  if [ "$PASS" -eq 1 ]; then
    title="MyAI 环境预检 - 通过"
  else
    title="MyAI 环境预检 - 不通过"
  fi
  if command -v zenity >/dev/null 2>&1; then
    zenity --text-info --title="$title" --filename="$tmp" --width=820 --height=620 2>/dev/null || true
    rm -f "$tmp"
    return 0
  fi
  if command -v kdialog >/dev/null 2>&1; then
    kdialog --title "$title" --textbox "$tmp" 820 620 2>/dev/null || true
    rm -f "$tmp"
    return 0
  fi
  if command -v yad >/dev/null 2>&1; then
    yad --text-info --title="$title" --filename="$tmp" --width=820 --height=620 2>/dev/null || true
    rm -f "$tmp"
    return 0
  fi
  if command -v gxmessage >/dev/null 2>&1; then
    gxmessage -center -title "$title" -file "$tmp" -buttons OK:0 2>/dev/null || true
    rm -f "$tmp"
    return 0
  fi
  if command -v xmessage >/dev/null 2>&1; then
    xmessage -center -title "$title" -file "$tmp" -buttons OK:0 2>/dev/null || true
    rm -f "$tmp"
    return 0
  fi
  rm -f "$tmp"
  return 1
}

show_window || true
if [ "$PASS" -eq 1 ]; then
  exit 0
fi
exit 1
