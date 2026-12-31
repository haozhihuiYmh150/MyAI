"""Record the runner at job startup and use its available CPUs for inference."""
import json
import os
import platform
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'launcher'))
import hardware

threads = len(os.sched_getaffinity(0)) if hasattr(os, 'sched_getaffinity') else (os.cpu_count() or 1)
setting = f'MYAI_THREADS={threads}'
print(setting)
with open(os.environ['GITHUB_ENV'], 'a', encoding='utf-8') as env:
    print(setting, file=env)

try:
    info = hardware.report()
    info['cpu']['available_threads'] = threads
    info['os'].update(platform=platform.platform(), image=os.getenv('ImageOS'),
                      image_version=os.getenv('ImageVersion'), python=platform.python_version())
    text = json.dumps(info, indent=2)
    print(text)
    if os.getenv('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as summary:
            print(f"### Runner: {info['cpu']['model']} ({threads} available threads)\n\n```json\n{text}\n```", file=summary)
except Exception as exc:
    print(f'::warning::Runner hardware report unavailable: {exc}')
