"""Record the Linux launcher and headed Chrome on a private Xvfb display."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess as sp
import time
import traceback

from playwright.sync_api import sync_playwright
import record_demo as demo


@contextmanager
def capture(video, report):
    start = time.monotonic()
    proc = sp.Popen(['ffmpeg', '-loglevel', 'error', '-f', 'x11grab', '-framerate', '20',
                     '-video_size', '1600x900', '-i', os.environ['DISPLAY'], '-c:v', 'libx264',
                     '-threads', '3', '-preset', 'veryfast', '-crf', '19', '-pix_fmt', 'yuv420p',
                     '-movflags', '+faststart', str(video)], stdin=sp.PIPE)
    try:
        yield
    finally:
        try:
            proc.communicate(b'q', timeout=30)
        except sp.TimeoutExpired:
            proc.kill()
            proc.wait()
            raise
        if proc.returncode:
            raise RuntimeError('X11 recording failed')
        report['video_s'] = demo.video_duration(video)
        elapsed = time.monotonic() - start
        if abs(elapsed - report['video_s']) > max(3, elapsed * .02):
            raise RuntimeError('Recording duration mismatch')


@contextmanager
def launcher(pkg, out, workspace):
    # Private flat package view: keep config/workspace and all session state isolated.
    root = out/'app'
    (root/'config').mkdir(parents=True)
    (root/'config/workspace').write_text(str(workspace) + '\n')
    for src in pkg.iterdir():
        if src.is_file():
            (root/src.name).symlink_to(src)
    port = demo.bench.free_port()
    env = {k: v for k, v in os.environ.items() if not k.startswith('MYAI_') and k != 'CI'}
    env.update(MYAI_RUNTIME_DIR=str(pkg/'.myai/runtime'), MYAI_WEB_PORT=str(port),
               MYAI_SPEC_MODE='mtp', BROWSER='/bin/true')
    with (out/'launcher.log').open('wb') as log:
        proc = sp.Popen(['bash', root/'MyAI.sh'], env=env, stdin=sp.DEVNULL,
                        stdout=log, stderr=sp.STDOUT, start_new_session=True)
        try:
            deadline = time.monotonic() + 180
            while proc.poll() is None and time.monotonic() < deadline:
                ids = sp.run(['xdotool', 'search', '--onlyvisible', '--name', 'MyAI$'],
                             stdout=sp.PIPE, text=True).stdout.split()
                if ids:
                    break
                time.sleep(.25)
            else:
                raise RuntimeError('Launcher dialog missing; see launcher.log')
            time.sleep(3)
            sp.run(['xdotool', 'windowactivate', '--sync', ids[-1], 'key', 'Return'], check=True, timeout=8)
            base = f'http://127.0.0.1:{port}'
            demo.web.wait_opencode_web(proc, base, timeout=180)
            yield base
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGTERM)
                try:
                    proc.wait(timeout=20)
                except sp.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait()


def record(args, case, out, report):
    task, source = demo.e2e.load_task(case)
    workspace = out/'workspace'
    workspace.mkdir()
    demo.e2e.prepare_workspace(source, task, workspace)
    prompt = (source/'demo.txt').read_text(encoding='utf-8').strip()
    with sync_playwright() as pw, capture(out/f'{case}.mp4', report), launcher(args.package, out, workspace) as base:
        browser = pw.chromium.launch(headless=False, executable_path=shutil.which('google-chrome'),
                                     args=['--start-maximized', '--disable-gpu', '--lang=zh-CN'])
        page = browser.new_page(no_viewport=True, locale='zh-CN')
        try:
            with (out/'events.jsonl').open('x') as trace:
                answer = demo.interact(page, base, workspace, prompt, args.timeout, report, trace,
                                       preview=args.preview)
            if answer:
                (out/'answer.md').write_text(answer + '\n', encoding='utf-8')
                report['reply_complete'] = True
            page.screenshot(path=out/'web.png')
        finally:
            browser.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--package', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--case', choices=demo.CASES)
    parser.add_argument('--preview', action='store_true', help='stop before submitting the prompt')
    parser.add_argument('--timeout', type=int, default=1500)
    args = parser.parse_args()
    args.package = args.package.resolve(strict=True)
    os.umask(0o077)
    failed = False
    for case in ([args.case] if args.case else demo.CASES):
        out = args.output.resolve()/case
        out.mkdir(parents=True)
        report = dict(case=case, preview=args.preview, reply_complete=False)
        try:
            record(args, case, out, report)
        except Exception as exc:
            failed = True
            report['error'] = str(exc)
            traceback.print_exc()
        finally:
            (out/'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
            print(report, flush=True)
    raise SystemExit(int(failed))
