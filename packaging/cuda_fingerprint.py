"""Identify the pinned Linux CUDA recipe independently of the product version."""

import hashlib
import json
from pathlib import Path


def fingerprint(root: Path) -> str:
    manifest = json.loads((root / 'manifest.json').read_text(encoding='utf-8'))
    inputs = {'llama_cpp': manifest['llama_cpp']['version']}
    for name in ('ubuntu-cuda.image', 'build_llama_ubuntu22.sh', 'check_glibc.py'):
        inputs[name] = hashlib.sha256((root / name).read_bytes()).hexdigest()
    return hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()


if __name__ == '__main__':
    print(fingerprint(Path(__file__).resolve().parent))
