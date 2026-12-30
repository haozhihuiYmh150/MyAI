#!/usr/bin/env python3
from __future__ import annotations

import argparse
import struct
import sys
from pathlib import Path

class GGUFError(ValueError):
    pass


def _read(stream, size: int) -> bytes:
    data = stream.read(size)
    if len(data) != size:
        raise GGUFError("unexpected end of GGUF file")
    return data


def _u32(stream) -> int:
    return struct.unpack("<I", _read(stream, 4))[0]


def _u64(stream) -> int:
    return struct.unpack("<Q", _read(stream, 8))[0]


def _string(stream) -> str:
    return _read(stream, _u64(stream)).decode("utf-8", errors="replace")


def _scalar(stream, value_type: int):
    formats = {
        0: "B",
        1: "b",
        2: "H",
        3: "h",
        4: "I",
        5: "i",
        6: "f",
        7: "?",
        10: "Q",
        11: "q",
        12: "d",
    }
    if value_type == 8:
        return _string(stream)
    fmt = formats.get(value_type)
    if fmt is None:
        raise GGUFError(f"unsupported GGUF value type: {value_type}")
    size = struct.calcsize("<" + fmt)
    return struct.unpack("<" + fmt, _read(stream, size))[0]


def _skip(stream, value_type: int, count: int) -> None:
    if count < 0:
        raise GGUFError("negative GGUF array length")
    if value_type == 8:
        for _ in range(count):
            stream.seek(_u64(stream), 1)
        return
    if value_type == 9:
        for _ in range(count):
            element_type = _u32(stream)
            _skip(stream, element_type, _u64(stream))
        return
    sizes = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
    size = sizes.get(value_type)
    if size is None:
        raise GGUFError(f"unsupported GGUF value type: {value_type}")
    stream.seek(size * count, 1)


def read_model_context(path: str | Path) -> int:
    with Path(path).open("rb") as stream:
        if _read(stream, 4) != b"GGUF":
            raise GGUFError("not a GGUF file")
        version = _u32(stream)
        if version == 1:
            _u32(stream)
            metadata_count = _u32(stream)
        else:
            _u64(stream)
            metadata_count = _u64(stream)

        architecture = None
        contexts: dict[str, int] = {}
        for _ in range(metadata_count):
            key = _string(stream)
            value_type = _u32(stream)
            if value_type == 9:
                element_type = _u32(stream)
                _skip(stream, element_type, _u64(stream))
                continue
            value = _scalar(stream, value_type)
            if key == "general.architecture":
                architecture = str(value)
            if key == "general.context_length" or key.endswith(".context_length"):
                if isinstance(value, (int, float)) and value > 0:
                    contexts[key] = int(value)
            if architecture and f"{architecture}.context_length" in contexts:
                return contexts[f"{architecture}.context_length"]

        if architecture and f"{architecture}.context_length" in contexts:
            return contexts[f"{architecture}.context_length"]
        if "general.context_length" in contexts:
            return contexts["general.context_length"]
        if contexts:
            return next(iter(contexts.values()))
        raise GGUFError("model context length not found")


def parse_context(value: str | int | None) -> int | None:
    if value is None:
        return None
    text = str(value).strip().lower()
    if not text:
        return None
    multiplier = 1
    if text.endswith("k"):
        multiplier = 1024
        text = text[:-1]
    elif text.endswith("m"):
        multiplier = 1024 * 1024
        text = text[:-1]
    return int(float(text) * multiplier)


def choose_context(
    model_max: int,
    override: str | int | None = None,
) -> int:
    if model_max <= 0:
        raise ValueError("model context length must be positive")
    override_tokens = parse_context(override)
    if override_tokens is None or override_tokens <= 0:
        return 0
    return min(override_tokens, model_max)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--override")
    parser.add_argument("--max-only", action="store_true")
    args = parser.parse_args()
    try:
        model_max = read_model_context(args.model)
        if args.max_only:
            print(model_max)
        else:
            print(choose_context(model_max, args.override))
    except (OSError, GGUFError, ValueError) as error:
        print(f"context error: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
