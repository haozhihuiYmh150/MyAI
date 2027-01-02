"""Film natural-language demos in OpenCode Web. No benchmark grading."""
import argparse
import base64
import http.client
import json
import re
import socket
import subprocess
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.parse
from pathlib import Path

import benchmark as bench
import benchmark_agent as agent
import e2e_agent as e2e
import web_smoke as web

CASES = ('redis_get_callchain', 'retail_sales_analysis')


def performance(metrics, log):
    values = {key: float(value) for key, value in re.findall(r'^llamacpp:(\S+)\s+(\S+)', metrics, re.M)}
    drafts, accepted, steps = (values.get('spec_decode_num_' + name + '_total')
                               for name in ('draft_tokens', 'accepted_tokens', 'drafts'))
    positions = {int(pos): count for key, count in values.items()
                 for pos in re.findall(r'spec_decode_num_accepted_tokens_per_pos_total\{position="(\d+)"\}', key)}
    turns = {}
    for line in log.splitlines():
        match = re.search(r'task\s+(\d+)\s*\|\s*(.*)', line)
        if not match:
            continue
        task, msg = match.groups()
        timing = re.match(r'(prompt )?eval time\s*=\s*([\d.]+) ms /\s*(\d+) tokens .*?([\d.]+) tokens per second', msg)
        draft = re.search(r'(\d+) accepted /\s*(\d+) generated\), mean len =\s*([\d.]+)', msg)
        if timing:
            prefix = 'prompt' if timing[1] else 'decode'
            row = turns.setdefault(task, {})
            row[prefix+'_ms'] = float(timing[2])
            row[prefix+'_tokens'] = int(timing[3])
            row[prefix+'_tps'] = float(timing[4])
        if draft:
            n, total = int(draft[1]), int(draft[2])
            turns.setdefault(task, {}).update(accepted=n, drafted=total, acceptance=n/total, mean_len=float(draft[3]))
    result = dict(drafted=drafts, accepted=accepted, verification_steps=steps,
                  acceptance=accepted/drafts if drafts and accepted is not None else None,
                  draft_len=drafts/steps if steps and drafts is not None else None,
                  accepted_len=accepted/steps if steps and accepted is not None else None,
                  mean_len=1+accepted/steps if steps and accepted is not None else None,
                  accepted_per_position=positions, requests=turns)
    for prefix in ('prompt', 'decode'):
        rows = [r for r in turns.values() if prefix+'_ms' in r]
        ms = sum(r[prefix+'_ms'] for r in rows)
        tokens = sum(r[prefix+'_tokens'] - (prefix == 'decode') for r in rows)
        result[prefix+'_tps'] = 1000*tokens/ms if ms else None
    return result


def poll_get(page, url, deadline, report, limit):
    # Only retry reads. Never re-submit a prompt or reset the task deadline.
    for attempt in range(5):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError('Web task deadline exceeded')
        try:
            return web.http_json('GET', url, timeout=min(limit, remaining))
        except (TimeoutError, ConnectionError, urllib.error.URLError, http.client.IncompleteRead) as exc:
            if isinstance(exc, urllib.error.HTTPError) and exc.code not in (408, 429, 500, 502, 503, 504):
                raise
            if attempt == 4 or time.monotonic() >= deadline:
                raise
            delay = min(2**attempt, deadline-time.monotonic())
            entry = dict(path=urllib.parse.urlsplit(url).path, retry=attempt+1,
                         reason=str(exc)[:200], delay_s=delay)
            report.setdefault('query_retries', []).append(entry)
            print(time.strftime('%T'), 'GET retry', entry, flush=True)
            page.wait_for_timeout(max(0, delay*1000))


class EventReader:
    def __init__(self, base, query, trace=None):
        self.trace = trace
        parsed = urllib.parse.urlsplit(base)
        self.host, self.port = parsed.hostname, parsed.port
        self.path = '/event' + query
        self.connected = threading.Event()
        self.idle = set()
        self.seen = 0
        self.error = None
        self.stopped = threading.Event()
        self.sock = None
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self.thread.start()
        if not self.connected.wait(10):
            raise TimeoutError('OpenCode event stream did not connect')

    def _run(self):
        try:
            sock = socket.create_connection((self.host, self.port), timeout=5)
            self.sock = sock
            request = (f'GET {self.path} HTTP/1.1\r\nHost: {self.host}:{self.port}\r\n'
                       'Accept: text/event-stream\r\nConnection: close\r\n\r\n')
            sock.sendall(request.encode())
            # Decode chunked HTTP before splitting SSE lines (large tool results span chunks).
            with http.client.HTTPResponse(sock) as response:
                response.begin()
                if response.status != 200:
                    raise RuntimeError(f'Event stream HTTP {response.status}')
                sock.settimeout(None)
                for line in response:
                    if self.stopped.is_set():
                        break
                    if not line.startswith(b'data:'):
                        continue
                    try:
                        event = json.loads(line[5:].strip())
                    except ValueError:
                        continue
                    self.seen += 1
                    if self.trace and event.get('type', '').startswith(('message.', 'session.')):
                        print(json.dumps({'ts': time.time(), **event}, ensure_ascii=False), file=self.trace, flush=True)
                    if event.get('type') == 'server.connected':
                        self.connected.set()
                    if event.get('type') in ('session.status', 'session.idle'):
                        props = event.get('properties') or {}
                        sid = props.get('sessionID')
                        status = props.get('status') or {}
                        if sid and (event.get('type') == 'session.idle' or status.get('type') == 'idle'):
                            self.idle.add(sid)
                if not self.stopped.is_set():
                    raise ConnectionError('OpenCode event stream closed')
        except Exception as exc:
            self.error = exc
        finally:
            if self.sock is not None:
                try:
                    self.sock.close()
                except OSError:
                    pass

    def wait_idle(self, sid, deadline):
        while time.monotonic() < deadline:
            if sid in self.idle:
                return
            if self.error is not None:
                raise self.error
            time.sleep(0.1)
        raise TimeoutError('Web task deadline exceeded')

    def stop(self):
        self.stopped.set()
        if self.sock is not None:
            try:
                self.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                self.sock.close()
            except OSError:
                pass


FEED = dict(showReasoningSummaries=True, shellToolPartsExpanded=True, editToolPartsExpanded=True)


def configure_demo(page, base):
    # OpenCode Web 1.18.18 reads these settings before mounting the timeline.
    page.add_init_script(f'''if (location.origin === {json.dumps(base)}) {{
        const settings = JSON.parse(localStorage.getItem('settings.v3') || '{{}}');
        settings.general = {{...settings.general, ...{json.dumps(FEED)}}};
        localStorage.setItem('settings.v3', JSON.stringify(settings));
    }}''')


def interact(page, base, workspace, prompt, timeout, report, trace, *, preview=False):
    configure_demo(page, base)
    directory = base64.urlsafe_b64encode(str(workspace).encode()).decode().rstrip('=')
    page.goto(f'{base}/{directory}/session', wait_until='domcontentloaded')
    page.locator('[data-action="prompt-model"]').filter(has_text='MyAI-9B').wait_for(timeout=60000)
    general = page.evaluate("JSON.parse(localStorage.getItem('settings.v3')).general")
    if not all(general.get(key) is True for key in FEED):
        raise RuntimeError('OpenCode Web feed settings were not applied')
    report['settings'] = {key: general[key] for key in FEED}
    # Read/grep/glob groups have their own disclosure, independent of the three switches.
    page.evaluate('''() => {
        window.demoStats = {expanded: 0, reasoningVisible: false};
        const seen = new WeakSet();
        setInterval(() => {
            for (const label of document.querySelectorAll('[data-component="context-tool-group-trigger"]')) {
                const button = label.closest('[aria-expanded]');
                if (!button || seen.has(button) || !button.getClientRects().length) continue;
                seen.add(button);
                if (button.getAttribute('aria-expanded') === 'false') button.click();
                requestAnimationFrame(() => {
                    if (button.getAttribute('aria-expanded') === 'true') window.demoStats.expanded++;
                });
            }
            const summary = document.querySelector('[data-component="reasoning-part"]');
            if (summary?.getClientRects().length) window.demoStats.reasoningVisible = true;
        }, 350);
    }''')
    editor = page.locator('[data-component="prompt-input"]')
    editor.fill(prompt)
    page.wait_for_timeout(1800)
    if preview:
        visible = editor.inner_text().replace('\u200b', '')
        if ''.join(prompt.split()) != ''.join(visible.split()):
            raise RuntimeError(f'Prompt mismatch: {visible!r}')
        return None
    query = '?' + urllib.parse.urlencode({'directory': str(workspace)})
    events = EventReader(base, query, trace)
    try:
        events.start()
        start = time.monotonic()
        pattern = re.compile(r'/(?:api/)?session/([^/]+)/(?:prompt_async|prompt)/?')
        with page.expect_response(lambda r: r.request.method == 'POST' and r.url.startswith(base+'/') and
                                  pattern.fullmatch(urllib.parse.urlsplit(r.url).path), timeout=60000) as sent:
            page.locator('[data-action="prompt-submit"]').click()
        if not sent.value.ok:
            raise RuntimeError(f'Prompt HTTP {sent.value.status}')
        sid = pattern.fullmatch(urllib.parse.urlsplit(sent.value.url).path)[1]
        print('submitted', sid, flush=True)
        report['session_id'] = sid
        deadline = start + timeout
        events.wait_idle(sid, deadline)
        print('session idle', sid, 'events=', events.seen, flush=True)
        history = poll_get(page, f'{base}/session/{sid}/message'+query, deadline, report, 30)
    finally:
        events.stop()
        events.thread.join(timeout=2)
        report['event_count'] = events.seen
        if not page.is_closed():
            report['feed'] = page.evaluate('window.demoStats')
    replies = [m for m in history if m['info']['role'] == 'assistant']
    if not replies:
        raise RuntimeError('No assistant reply in session history')
    last = replies[-1]['info']
    if last.get('error'):
        raise RuntimeError(str(last['error'])[:500])
    if not (last.get('time', {}).get('completed') and last.get('finish') not in (None, 'tool-calls')):
        raise RuntimeError('Assistant reply did not complete')
    wall_ms = round(1000*(time.monotonic()-start))
    answer = '\n\n'.join(part['text'] for part in replies[-1]['parts']
                         if part['type'] == 'text' and not part.get('synthetic')).strip()
    if not answer:
        raise RuntimeError('No visible final reply')
    report['wall_ms'] = wall_ms
    page.wait_for_timeout(8000)
    return answer


def video_duration(path):
    return float(subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                                          '-of', 'default=nw=1:nk=1', str(path)], text=True))


def record(workspace, env, opencode, prompt, timeout, out, report):
    from playwright.sync_api import sync_playwright
    port = bench.free_port()
    base = f'http://127.0.0.1:{port}'
    with (out/'web.log').open('wb') as log, sync_playwright() as pw:
        server = subprocess.Popen([opencode, 'web', '--pure', '--print-logs', '--hostname', '127.0.0.1', '--port', str(port)],
                                  cwd=workspace, env={**env, 'PWD': str(workspace)}, stdin=subprocess.DEVNULL,
                                  stdout=log, stderr=subprocess.STDOUT)
        try:
            web.wait_opencode_web(server, base)
            browser = pw.chromium.launch(args=['--disable-gpu'])
            size = {'width': 1600, 'height': 900}
            context = browser.new_context(viewport=size, locale='zh-CN', record_video_dir=str(out), record_video_size=size)
            page = context.new_page()
            started = time.monotonic()
            try:
                with (out/'events.jsonl').open('x', encoding='utf-8') as trace:
                    return interact(page, base, workspace, prompt, timeout, report, trace)
            finally:
                report['record_wall_s'] = round(time.monotonic()-started, 3)
                context.close()
                Path(page.video.path()).rename(out/'raw.webm')
                browser.close()
        finally:
            web.stop_process(server)


def run_case(case, info, args, out):
    task, case_dir = e2e.load_task(case)
    prompt = (case_dir/'demo.txt').read_text(encoding='utf-8').strip()
    runtime = info['runtime_root']
    opencode = bench.find_binary(runtime/'runtime'/'opencode', {'opencode'})
    port = bench.free_port()
    report = dict(case=case, mode='demo', reply_complete=False, spec_type=info['spec_type'], max_draft=int(info['spec_n']))
    log = out/'llama.log'
    with tempfile.TemporaryDirectory(prefix='myai-film-') as tmp:
        root = Path(tmp)
        workspace = root/'workspace'
        workspace.mkdir()
        e2e.prepare_workspace(case_dir, task, workspace)
        proc, sampler, ready, ctx = agent.start_server(server=bench.find_server(runtime,'gpu'), model=info['model'],
            draft=info['draft'], alias=info['alias'], backend='gpu', gpu_index=args.gpu_index, threads=args.threads,
            kv_type=info['kv_type'], spec_type=info['spec_type'], spec_n=info['spec_n'], port=port, log_path=log, metrics=True)
        report.update(server_ready_ms=ready, context_tokens=ctx)
        try:
            e2e.write_workspace_config(root, workspace, port, ctx, task.get('permission'))
            answer = record(workspace, agent.opencode_environment(root, runtime), opencode, prompt, args.timeout, out, report)
            (out/'answer.md').write_text(answer + '\n', encoding='utf-8')
            report['reply_complete'] = True
        except Exception as exc:
            report['error'] = str(exc)
            traceback.print_exc()
        finally:
            metrics = ''
            try:
                metrics = bench.http_get(f'http://127.0.0.1:{port}/metrics', timeout=10)
            except Exception as exc:
                report['metrics_error'] = str(exc)
            finally:
                web.stop_process(proc, sampler)
            (out/'metrics.txt').write_text(metrics)
            report.update(peak_rss_mib=round(sampler.peak_rss_bytes/2**20), peak_vram_mib=sampler.peak_vram_mb,
                          performance=performance(metrics, log.read_text(errors='replace')))
            (out/'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
    if (out/'raw.webm').exists():
        subprocess.run(['ffmpeg','-loglevel','error','-nostdin','-i',str(out/'raw.webm'),'-c:v','libx264',
                        '-threads','4','-preset','veryfast','-crf','19','-pix_fmt','yuv420p','-movflags','+faststart',
                        str(out/f'{case}.mp4')], check=True, timeout=90)
        report['video_s'] = video_duration(out/f'{case}.mp4')
        report['video_timing_ok'] = abs(report['video_s']-report['record_wall_s']) < max(1, report['record_wall_s']*0.01)
        (out/'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(case, report['reply_complete'], report.get('error'), flush=True)
    return report['reply_complete'] and report.get('video_timing_ok')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--package', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--case', choices=CASES)
    parser.add_argument('--threads', type=int, default=8)
    parser.add_argument('--gpu-index', type=int, default=0)
    parser.add_argument('--timeout', type=int, default=1200)
    args = parser.parse_args()
    pkg = args.package.resolve()
    info = web.read_package(pkg, str(pkg/'.myai/runtime'))
    failed = []
    for case in ([args.case] if args.case else CASES):
        print(time.strftime('%F %T'), 'START', case, flush=True)
        out = args.output.resolve()/case
        out.mkdir(parents=True, exist_ok=False)
        try:
            if run_case(case, info, args, out):
                continue
        except Exception:
            traceback.print_exc()
        failed.append(case)
    print('DONE failed:', failed)
    raise SystemExit(bool(failed))
