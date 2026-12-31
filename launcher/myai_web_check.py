"""Windows diagnostics: use OpenCode's local HTTP API and inspect the whole turn."""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path


def run_web(opencode, workspace, env, prompt, *, session, label, model, timeout=1200):
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    base = f'http://127.0.0.1:{port}'
    query = '?' + urllib.parse.urlencode({'directory': str(workspace)})
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.monotonic() + timeout

    def request(path, payload=None, limit=30):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(f'{label}: Web request timed out')
        data = None if payload is None else json.dumps(payload).encode()
        req = urllib.request.Request(base + path + query, data, {'Content-Type': 'application/json'})
        with client.open(req, timeout=min(limit, remaining)) as response:
            return json.load(response)

    with (session / f'opencode-{label}.log').open('wb') as log:
        process = subprocess.Popen([str(opencode), 'serve', '--pure', '--hostname', '127.0.0.1', '--port', str(port)],
                                   cwd=workspace, env={**env, 'PWD': str(workspace)}, stdin=subprocess.DEVNULL,
                                   stdout=log, stderr=subprocess.STDOUT)
        try:
            ready_by = time.monotonic() + min(timeout, 60)
            while time.monotonic() < ready_by:
                if process.poll() is not None:
                    raise RuntimeError(f'OpenCode server exited: {process.returncode}')
                try:
                    if request('/global/health', limit=2).get('healthy'):
                        break
                except OSError:
                    pass
                time.sleep(0.5)
            else:
                raise TimeoutError('OpenCode server not ready')
            sid = request('/session', {'title': 'myai-smoke-' + label})['id']
            path = f'/session/{sid}/message'
            result = request(path, {'model': {'providerID': 'llama.cpp', 'modelID': model},
                                    'parts': [{'type': 'text', 'text': prompt}]}, limit=timeout)
            if result['info'].get('error') or not result['info'].get('time', {}).get('completed'):
                raise RuntimeError(f'{label}: incomplete or failed assistant reply')
            events = []
            for message in request(path):
                if message['info']['role'] != 'assistant':
                    continue
                for part in message['parts']:
                    kind = {'tool': 'tool_use', 'step-finish': 'step_finish'}.get(part['type'])
                    if kind:
                        events.append({'type': kind, 'part': part})
            events.extend({'type': 'text', 'part': part} for part in result['parts'] if part['type'] == 'text')
            return events
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def check(opencode, model, session):
    with tempfile.TemporaryDirectory(prefix='myai-agent-') as tmp:
        workspace = Path(tmp)
        (workspace / 'read.txt').write_text('hello, world!\n', encoding='utf-8')
        (workspace / 'search.txt').write_text('alpha\nrg-needle-7c21\nomega\n', encoding='utf-8')
        for tool, prompt, expected in (
            ('read', 'Use the read tool to read read.txt. Reply with its content.', 'hello, world!'),
            ('grep', 'Use the grep tool to find rg-needle-7c21 here. Reply with the matching line.', 'rg-needle-7c21'),
        ):
            start = time.monotonic()
            events = run_web(opencode, workspace, os.environ, prompt, session=session, label=tool, model=model)
            if not any(e['type'] == 'tool_use' and e['part']['tool'] == tool
                       and e['part']['state']['status'] == 'completed'
                       and expected in e['part']['state']['output'] for e in events):
                raise RuntimeError(f'{tool}: missing completed tool with matching output')
            print('opencode_read_ok' if tool == 'read' else 'opencode_rg_ok', flush=True)
            print(f'bench_opencode_{tool}_ms={int((time.monotonic()-start)*1000)}', flush=True)


if __name__ == '__main__':
    check(sys.argv[1], sys.argv[2], Path(sys.argv[3]))
