#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUTPUT_DIR="${1:-$ROOT/llama-runtime}"
LLAMA_VERSION="${LLAMA_VERSION:-b11418}"
LLAMA_COMMIT="${LLAMA_COMMIT:-9871df5911a03a813518bcd623ee2eba91bf32aa}"
BUILD_DIR="${LLAMA_BUILD_DIR:-/tmp/myai-llama-ubuntu22-build}"
MAX_GLIBC="${MYAI_CUDA_MAX_GLIBC:-2.35}"

apt-get update
apt-get install -y --no-install-recommends \
  ca-certificates \
  git \
  build-essential \
  cmake \
  ninja-build \
  libssl-dev \
  python3

rm -rf "$BUILD_DIR"
mkdir -p "$BUILD_DIR/source"
git -C "$BUILD_DIR/source" init -q
git -C "$BUILD_DIR/source" remote add origin https://github.com/ggml-org/llama.cpp.git
git -C "$BUILD_DIR/source" fetch --depth 1 origin "$LLAMA_COMMIT"
git -C "$BUILD_DIR/source" checkout -q --detach FETCH_HEAD

cmake -S "$BUILD_DIR/source" -B "$BUILD_DIR/build" -G Ninja \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_INSTALL_RPATH='$ORIGIN' \
  -DCMAKE_BUILD_WITH_INSTALL_RPATH=ON \
  -DGGML_BACKEND_DL=ON \
  -DGGML_NATIVE=OFF \
  -DGGML_CPU_ALL_VARIANTS=ON \
  -DGGML_CUDA=ON \
  -DGGML_CUDA_NCCL=OFF \
  -DGGML_CUDA_CCCL_VERSION=v3.4.3 \
  -DCMAKE_CUDA_ARCHITECTURES="75-virtual;80-virtual;86-real;89-real;90-virtual;120a-real" \
  -DLLAMA_BUILD_UI=OFF \
  -DLLAMA_USE_PREBUILT_UI=OFF
cmake --build "$BUILD_DIR/build" --config Release -j "$(nproc)"

rm -rf "$OUTPUT_DIR"
mkdir -p "$OUTPUT_DIR/llama" "$OUTPUT_DIR/cudart"
cp -a "$BUILD_DIR/build/bin/." "$OUTPUT_DIR/llama/"
cp -a "$BUILD_DIR/source/LICENSE" "$OUTPUT_DIR/llama/LICENSE"
cp -L /usr/local/cuda/lib64/libcudart.so.12 "$OUTPUT_DIR/cudart/"
cp -L /usr/local/cuda/lib64/libcublas.so.12 "$OUTPUT_DIR/cudart/"
cp -L /usr/local/cuda/lib64/libcublasLt.so.12 "$OUTPUT_DIR/cudart/"

python3 "$ROOT/packaging/check_glibc.py" --max-version "$MAX_GLIBC" "$OUTPUT_DIR/llama" "$OUTPUT_DIR/cudart"

LLAMA_ARCHIVE="llama-$LLAMA_VERSION-bin-ubuntu-22.04-cuda-12.8-x64.tar.gz"
CUDART_ARCHIVE="cudart-llama-$LLAMA_VERSION-bin-ubuntu-22.04-cuda-12.8-x64.tar.gz"
tar -czf "$OUTPUT_DIR/$LLAMA_ARCHIVE" \
  --transform "s,^\.,llama-$LLAMA_VERSION," \
  -C "$OUTPUT_DIR/llama" .
tar -czf "$OUTPUT_DIR/$CUDART_ARCHIVE" \
  --transform "s,^\.,cudart-llama-$LLAMA_VERSION," \
  -C "$OUTPUT_DIR/cudart" .
(
  cd "$OUTPUT_DIR"
  sha256sum "$LLAMA_ARCHIVE" "$CUDART_ARCHIVE" > SHA256SUMS
)
ls -lh "$OUTPUT_DIR"/*.tar.gz "$OUTPUT_DIR/SHA256SUMS"
