#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."
lock=packaging/ubuntu-cuda.lock
if [[ ! -s "$lock" ]]; then
  echo 'Missing packaging/ubuntu-cuda.lock. Run Publish Ubuntu CUDA Runtime on main and commit the lock from its summary.' >&2
  exit 1
fi

archive=llama-b11418-bin-ubuntu-22.04-cuda-12.8-x64.tar.gz
cudart=cudart-$archive
{
  read -r tag
  read -r build_fingerprint
  read -r llama_hash llama_file
  read -r cudart_hash cudart_file
  [[ "$tag" =~ ^runtime-b11418-ubuntu22-cuda12\.8-r[1-9][0-9]*$ &&
     "$llama_file" == "$archive" && "$cudart_file" == "$cudart" &&
     "$llama_hash" =~ ^[0-9a-f]{64}$ && "$cudart_hash" =~ ^[0-9a-f]{64}$ ]]
} < "$lock" || { echo "Invalid $lock" >&2; exit 1; }

actual=$(python3 packaging/cuda_fingerprint.py)
if [[ "$build_fingerprint" != "build_fingerprint=$actual" ]]; then
  echo "CUDA build inputs changed ($tag): $build_fingerprint, current=$actual" >&2
  echo 'Run Publish Ubuntu CUDA Runtime with a new revision and update packaging/ubuntu-cuda.lock.' >&2
  exit 1
fi

dir=$(mktemp -d)
trap 'rm -rf "$dir"' EXIT
echo "Downloading pinned Ubuntu CUDA runtime: $tag"
gh release download "$tag" --repo haozhihuiYmh150/MyAI --dir "$dir" \
  --pattern "$archive" --pattern "$cudart"
(
  cd "$dir"
  printf '%s  %s\n' "$llama_hash" "$archive" "$cudart_hash" "$cudart" | sha256sum --check -
)
unset GH_TOKEN
python3 packaging/build.py --target ubuntu-x64 "$@" \
  --llama-gpu-archive "$dir/$archive" --llama-gpu-cudart-archive "$dir/$cudart"
