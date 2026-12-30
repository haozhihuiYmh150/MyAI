#!/usr/bin/env python3
from __future__ import annotations

import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "launcher"))
import myai_context


def gguf_string(value: str) -> bytes:
    data = value.encode("utf-8")
    return struct.pack("<Q", len(data)) + data


def gguf_metadata(key: str, value_type: int, value: bytes) -> bytes:
    return gguf_string(key) + struct.pack("<I", value_type) + value


def make_gguf(context_length: int) -> bytes:
    tokens = b"".join(gguf_string(token) for token in ("<s>", "</s>", "hello"))
    entries = [
        gguf_metadata("general.architecture", 8, gguf_string("qwen35")),
        gguf_metadata("tokenizer.ggml.tokens", 9, struct.pack("<IQ", 8, 3) + tokens),
        gguf_metadata("qwen35.context_length", 4, struct.pack("<I", context_length)),
    ]
    return b"GGUF" + struct.pack("<IQQ", 3, 0, len(entries)) + b"".join(entries)


class ContextTests(unittest.TestCase):
    def test_reads_gguf_context_length_and_skips_arrays(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "model.gguf"
            path.write_bytes(make_gguf(262144))
            self.assertEqual(myai_context.read_model_context(path), 262144)

    def test_auto_uses_llama_fit(self) -> None:
        self.assertEqual(myai_context.choose_context(262144), 0)
        self.assertEqual(myai_context.choose_context(262144, override="0"), 0)
        self.assertEqual(myai_context.choose_context(65536), 0)

    def test_model_cap_and_override(self) -> None:
        self.assertEqual(myai_context.choose_context(262144, override="200k"), 204800)
        self.assertEqual(myai_context.choose_context(262144, override="512k"), 262144)
        self.assertEqual(myai_context.choose_context(65536, override="128k"), 65536)
        self.assertEqual(myai_context.choose_context(262144, override="131072"), 131072)


if __name__ == "__main__":
    unittest.main(verbosity=2)
