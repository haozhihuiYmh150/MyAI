"""Run one bounded Linux recording. Optionally stage a small heartbeat summary."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from record_demo import CASES


def snapshot(out, start, rc):
    report = {}
    if (out/'report.json').exists():
        try:
            report = json.loads((out/'report.json').read_text())
        except ValueError:  # Video metadata update in progress.
            pass
    calls, steps = set(), set()
    if (out/'events.jsonl').exists():
        with (out/'events.jsonl').open() as events:
            for line in events:
                if not line.endswith('\n'):
                    break
                part = json.loads(line)['properties'].get('part') or {}
                if part.get('type') == 'tool':
                    calls.add(part.get('callID') or part['id'])
                if part.get('type') == 'step-start':
                    steps.add(part['id'])
    state = 'running'
    if rc is not None:
        state = 'recorded' if rc == 0 else 'failed'
        if rc in (124, 137) or report.get('error') == 'Web task deadline exceeded':
            state = 'timeout'
    data = dict(mode='demo', run=out.parent.name, case=out.name, updated_at=time.strftime('%FT%T%z'),
                elapsed_s=int(time.monotonic()-start), status=state, exit_code=rc,
                tool_calls=len(calls), steps=len(steps))
    for src, fields in [(report, ('reply_complete','video_timing_ok','peak_vram_mib')),
                        (report.get('performance', {}), ('acceptance','decode_tps'))]:
        data.update({k:src[k] for k in fields if isinstance(src.get(k), (int,float))})
    return data


def publish(data, repo):
    print(json.dumps(data), flush=True)
    if not repo:
        return
    # The existing heartbeat owns commit/push. Never stage logs or model output.
    with tempfile.NamedTemporaryFile(dir=repo, mode='w', delete=False) as f:
        json.dump(data, f)
    os.replace(f.name, repo/'myai_status.json')
    subprocess.run(['git','-C',str(repo),'add','--','myai_status.json'], check=True, timeout=5)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--package', required=True)
    parser.add_argument('--case', choices=CASES, required=True)
    parser.add_argument('--timeout', type=int, default=1800)
    parser.add_argument('--heartbeat-repo', type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    run = Path(tempfile.mkdtemp(prefix='diagnostic.', dir=Path.cwd()))
    print(run, flush=True)
    start = time.monotonic()
    cmd = ['timeout','-k','10',str(args.timeout+180),sys.executable,'-u',
           str(Path(__file__).with_name('record_demo.py')), '--package',args.package,
           '--output',str(run),'--case',args.case,'--timeout',str(args.timeout)]
    with (run/'run.log').open('w') as log:
        proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT)
        while True:
            rc = proc.poll()
            try:
                publish(snapshot(run/args.case, start, rc), args.heartbeat_repo)
            except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
                print('heartbeat error:', exc, flush=True)
            if rc is not None:
                return rc
            try:
                proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                pass


if __name__ == '__main__':
    sys.exit(main())
