"""Single-worker, authenticated System One gateway and private Piccolo worker."""
import argparse
import asyncio
import contextlib
import fcntl
import hashlib
import hmac
import io
import ipaddress
import json
import math
import os
from pathlib import Path
import re
import secrets
import signal
import socket
import subprocess
import tempfile
import time

import httpx
import uvicorn
import zstandard
from starlette.applications import Starlette
from starlette.requests import ClientDisconnect
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Route
from assets import BASE, DEFAULT, MODELS, extract, need, verify

LIMIT = 131072
MAX_PENDING = 8


def reply(code, message):
    return JSONResponse({'error': message}, status_code=code, headers={'Cache-Control': 'no-store'})


def principal(header, state):
    match = re.fullmatch(r'Bearer (pc_([a-f0-9]{32})\.[A-Za-z0-9_-]{43})', header)
    if not match:
        return None
    token, handle = match.groups()
    try:
        expected = (state / 'clients' / handle).read_bytes().strip()
    except OSError:
        return None
    if hmac.compare_digest(hashlib.sha256(token.encode()).hexdigest().encode(), expected):
        return handle
    return None


def parse(data, encoding, model):
    if encoding == 'zstd':
        with zstandard.ZstdDecompressor(max_window_size=8192).stream_reader(io.BytesIO(data)) as stream:
            data = stream.read(LIMIT + 1)
    else:
        need(encoding in ('', 'identity'), 'encoding')
    need(len(data) <= LIMIT, 'size')
    value = json.loads(data)
    need(isinstance(value, dict) and value.get('model') == model, 'model')
    need(set(value) == {'model', 'questions', 'state'}, 'fields')
    need(isinstance(value['state'], (str, dict, list)), 'state')
    questions = value['questions']
    need(isinstance(questions, dict) and 0 < len(questions) <= 16, 'questions')
    for key, question in questions.items():
        need(0 < len(key) <= 192 and isinstance(question, dict), 'key')
        need(question.get('type') in ('choice', 'noul', 'score'), 'type')
        need(isinstance(question.get('instructions'), str), 'instructions')
        criteria = question.get('criteria')
        need(criteria is None or (isinstance(criteria, (list, dict)) and len(criteria) <= 64), 'criteria')
    json.dumps(value, allow_nan=False).encode()
    return value


def probability(p):
    return type(p) in (int, float) and math.isfinite(p) and 0 <= p <= 1


def validate(result, payload):
    need(result.get('model') == payload['model'], 'model')
    need(result['answers'].keys() == payload['questions'].keys(), 'answers')
    for key, q in payload['questions'].items():
        ans = result['answers'][key]
        need(ans['type'] == q['type'], 'method')
        if q['type'] == 'noul':
            need(probability(ans['noul']), 'noul')
        elif q['type'] == 'choice':
            probs = ans['probabilities']
            need(probs.keys() == q['criteria'].keys() and all(map(probability, probs.values()))
                 and abs(sum(probs.values())-1) <= 0.0001 and probs[ans['choice']] == max(probs.values())
                 and probability(ans['confidence']), 'choice')
        else:
            need(math.isfinite(ans['score']), 'score')
    need(result['usage']['output_tokens'] == 0 and result['usage']['input_tokens'] > 0, 'usage')
    return {k: result[k] for k in ('model', 'answers', 'usage')}


@contextlib.contextmanager
def worker(folder, state, model, ctx, threads):
    with (state / 'worker.lock').open('a') as lock, tempfile.TemporaryDirectory(dir=state) as tmp:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        verify(folder, model)
        dest = Path(tmp) / 'bin'
        extract(folder, dest)
        keyfile = Path(tmp) / 'private.key'
        key = secrets.token_urlsafe(36)
        keyfile.write_text(key + '\n')
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        args = [str(dest / 'llama-server'), '--model', str(folder / (model + '.gguf')), '--alias', model,
                '--host', '127.0.0.1', '--port', str(port), '--api-key-file', str(keyfile),
                '--no-slots', '--no-cache-prompt', '--cache-ram', '0', '--no-context-shift',
                '--parallel', '1', '--gpu-layers', '0', '--ctx-size', str(ctx), '--batch-size', str(ctx),
                '--ubatch-size', str(ctx), '--threads', str(threads), '--threads-batch', str(threads),
                '--poll', '0', '--poll-batch', '0', '--log-disable']
        proc = subprocess.Popen(args, cwd=dest, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, env={'PATH': '/usr/bin:/bin', 'HOME': tmp})
        try:
            yield proc, f'http://127.0.0.1:{port}', key
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=12)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def application(state, model, proc, url, key, slow_cpu=False, slow_limit=120):
    lock = asyncio.Lock()
    pending = set()
    @contextlib.asynccontextmanager
    async def lifespan(app):
        async with httpx.AsyncClient(base_url=url, headers={'Authorization': 'Bearer ' + key},
                                     timeout=slow_limit, trust_env=False) as client:
            app.state.backend = client
            deadline = time.monotonic() + 240
            while time.monotonic() < deadline:
                need(proc.poll() is None, '推理进程已退出，请检查内存和运行库')
                try:
                    res = await client.get('/v1/models', timeout=2)
                    if res.status_code == 200 and any(
                        row['id'] == model and row['architecture']['output_modalities'] == ['decisions']
                        for row in res.json()['data']
                    ):
                        break
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(.4)
            else:
                raise TimeoutError('Piccolo 启动超时')
            print(f'{model} ready. One private inference worker.', flush=True)
            async def monitor():
                while proc.poll() is None:
                    await asyncio.sleep(2)
                os.kill(os.getpid(), signal.SIGTERM)
            watcher = asyncio.create_task(monitor())
            try:
                yield
            finally:
                for task in list(tasks):
                    task.cancel()
                await asyncio.gather(*list(tasks), return_exceptions=True)
                watcher.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await watcher

    async def health(request):
        try:
            res = await request.app.state.backend.get('/health', timeout=2)
            if proc.poll() is None and res.status_code == 200:
                return JSONResponse({'ready': True})
        except httpx.HTTPError:
            pass
        return reply(503, 'unavailable')

    async def api(request):
        user = principal(request.headers.get('authorization', ''), state)
        if not user:
            return reply(401, 'unauthorized')
        if request.method in ('GET', 'HEAD'):
            return JSONResponse({'models': [{'name': model, 'description': 'Private Piccolo GGUF',
                                             'release_date': ''}]}, headers={'Cache-Control':'no-store'})
        if user in pending or len(pending) >= MAX_PENDING:
            return reply(429, 'busy')
        pending.add(user)
        transferred = False
        try:
            try:
                data = bytearray()
                async with asyncio.timeout(5):
                    async for chunk in request.stream():
                        if len(data) + len(chunk) > LIMIT:
                            return reply(413, 'too large')
                        data.extend(chunk)
                payload = parse(data, request.headers.get('content-encoding', '').lower(), model)
            except (ClientDisconnect, ValueError, TypeError, OverflowError, RecursionError, zstandard.ZstdError):
                return reply(400, 'invalid request')
            # Ordinary deployments retain status codes and a short queue deadline.
            if not slow_cpu:
                return await infer(request, user, payload, 8.5)
            # Opt-in on slow intranet CPUs. JSON permits leading whitespace. Send
            # progress without emitting a decision until the result is validated.
            task = asyncio.create_task(infer(request, user, payload, slow_limit))
            tasks.add(task)
            task.add_done_callback(tasks.discard)
            task.add_done_callback(lambda _: pending.discard(user))
            transferred = True
            if (await asyncio.wait([task], timeout=1.5))[0]:
                return task.result()
            async def progress():
                while not task.done():
                    yield b' \n'
                    await asyncio.wait([task], timeout=1.5)
                yield task.result().body
            return StreamingResponse(progress(), media_type='application/json',
                                     headers={'Cache-Control': 'no-store', 'X-Accel-Buffering':'no'})
        except TimeoutError:
            return reply(408, 'read timeout')
        finally:
            if not transferred:
                pending.discard(user)

    tasks = set()

    async def infer(request, user, payload, limit):
        try:
            start = time.monotonic()
            async with asyncio.timeout(limit):
                async with lock:
                    if not slow_cpu and await request.is_disconnected():
                        return reply(499, 'client closed')
                    if principal(request.headers['authorization'], state) != user:
                        return reply(401, 'revoked')
                    wait_ms = round((time.monotonic() - start)*1000)
                    response = await request.app.state.backend.post('/v1/systemone', json=payload)
                    if response.status_code != 200:
                        return reply(422 if response.status_code < 500 else 503, 'inference rejected')
                    result = validate(response.json(), payload)
            if principal(request.headers['authorization'], state) != user:
                return reply(401, 'revoked')
            print(json.dumps({'op': 'decision', 'queued_ms': wait_ms,
                              'total_ms': round((time.monotonic()-start)*1000),
                              'input_tokens': result['usage']['input_tokens']}), flush=True)
            return JSONResponse(result, headers={'Cache-Control':'no-store'})
        except (TimeoutError, httpx.TimeoutException):
            return reply(504, 'deadline exceeded')
        except (httpx.HTTPError, KeyError, ValueError, TypeError, AttributeError, OverflowError):
            return reply(502, 'invalid inference result')

    return Starlette(routes=[Route('/health', health), Route('/v1/models', api),
                             Route('/v1/systemone', api, methods=['POST'])], lifespan=lifespan)


def shutdown(signum, frame):
    raise SystemExit(0)


def main():
    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--assets', type=Path, default=BASE / 'assets')
    p.add_argument('--state', type=Path, required=True)
    p.add_argument('--model', choices=MODELS, default=DEFAULT)
    p.add_argument('--slow-cpu', action='store_true', help='对慢速 CPU 启用最长 120 秒的 JSON 分块响应')
    p.add_argument('--slow-limit', type=int, default=120, help='慢速 CPU 单次推理含排队时限，10 至 300 秒')
    p.add_argument('--host', default='127.0.0.1')
    p.add_argument('--port', type=int, default=19081)
    p.add_argument('--tls-cert')
    p.add_argument('--tls-key')
    p.add_argument('--ctx', type=int, choices=[2048, 4096, 8192], default=4096)
    p.add_argument('--threads', type=int, default=4)
    a = p.parse_args()
    need(10 <= a.slow_limit <= 300 and (a.slow_cpu or a.slow_limit == 120),
         '自定义 --slow-limit 必须与 --slow-cpu 配套使用，范围为 10 至 300 秒')
    host = ipaddress.ip_address(a.host)
    need(host.is_private and not host.is_unspecified and not host.is_link_local, '请指定回环或内网地址')
    need(bool(a.tls_key) == bool(a.tls_cert) and (host.is_loopback or a.tls_cert), '非回环地址必须配置 TLS')
    need(0 < a.threads <= 256, '线程数错误')
    state = a.state.resolve()
    state.mkdir(parents=True, exist_ok=True)
    need(not (state.stat().st_mode & 0o077), '请使用权限为 0700 的独立服务目录')
    with worker(a.assets.resolve(), state, a.model, a.ctx, a.threads) as backend:
        uvicorn.run(application(state, a.model, *backend, slow_cpu=a.slow_cpu, slow_limit=a.slow_limit), host=a.host, port=a.port,
                    ssl_certfile=a.tls_cert, ssl_keyfile=a.tls_key, access_log=False,
                    proxy_headers=False, server_header=False, ws='none', limit_concurrency=48,
                    timeout_keep_alive=5, timeout_graceful_shutdown=15)


if __name__ == '__main__':
    main()
