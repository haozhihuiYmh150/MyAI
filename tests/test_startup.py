import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'launcher' / 'myai_startup.py'


class StartupTests(unittest.TestCase):
    def test_automatic_and_manual_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            draft = Path(tmp) / '草稿 model.gguf'
            digest = hashlib.sha256(b'draft').hexdigest()

            def choose(total, free, mode='auto', context=0):
                cmd = [sys.executable, '-I', SCRIPT, tmp, tmp, draft, digest,
                       str(total), str(free), str(context), '0']
                return int(subprocess.check_output(cmd, env=dict(os.environ, MYAI_SPEC_MODE=mode)))

            self.assertEqual(choose(24576, 22000), 0)
            draft.write_bytes(b'draft')
            self.assertEqual(choose(16384, 15000), 0)
            self.assertEqual(choose(24576, 22000), 131072)
            self.assertEqual(choose(24576, 10239), 0)
            self.assertEqual(choose(24576, 10240), 65536)
            self.assertEqual(choose(24576, 22000, 'mtp'), 0)
            self.assertEqual(choose(12288, 11920, 'dflash'), 131072)
            self.assertEqual(choose(24576, 22000, context=200960), 0)
            draft.write_bytes(b'invalid')
            self.assertEqual(choose(24576, 22000, 'dflash'), 0)


if __name__ == '__main__':
    unittest.main()
