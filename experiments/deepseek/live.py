"""Run only public regression fixtures in a throwaway Hub with a test-only API transport."""

import datetime
import hashlib
import json
import os
import secrets
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

MODEL = "deepseek-flash"


def sha(t):
    return hashlib.sha256(t.encode()).hexdigest()


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds")


def receipt(ans, payload, start, phase):
    u = ans["usage"]
    c = ans["choices"][0]
    a = c["message"]["content"]
    assert u["prompt_tokens"] + u["completion_tokens"] == u["total_tokens"]
    assert u["prompt_cache_hit_tokens"] + u["prompt_cache_miss_tokens"] == u["prompt_tokens"]
    assert isinstance(a, str)
    return dict(
        utc=now(),
        phase=phase,
        model=ans["model"],
        requestHash=sha(ans["id"]),
        inputHash=sha(json.dumps(payload["messages"], ensure_ascii=False, separators=(",", ":"))),
        answerHash=sha(a),
        ms=int((time.monotonic() - start) * 1000),
        finish=c["finish_reason"],
        usage=u,
    )


def center(invoke, wd, groups=None):
    wd = Path(wd).resolve()
    (wd / "log").mkdir(parents=True, exist_ok=True)
    secret = secrets.token_hex(32)
    lock = threading.Lock()

    def log(row):
        with lock, (wd / "log/usage.jsonl").open("a") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    class Endpoint(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            if self.path != "/v1/chat/completions" or self.headers.get("Authorization") != "Bearer " + secret:
                return self.send_error(403)
            try:
                n = int(self.headers["Content-Length"])
                assert 0 < n < 55000
                q = json.loads(self.rfile.read(n))
                assert q["model"] == MODEL and len(q["messages"]) == 2 and 0 < q["max_tokens"] <= 384
                req = dict(
                    model=MODEL,
                    temperature=0,
                    thinking=dict(type="disabled"),
                    max_tokens=q["max_tokens"],
                    messages=q["messages"],
                )
                start = time.monotonic()
                ans = invoke(req)
                log(
                    receipt(
                        ans,
                        req,
                        start,
                        "propose"
                        if q["messages"][0]["content"].startswith("Rewrite the instruction")
                        else "center",
                    )
                )
                body = json.dumps(ans).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except Exception as e:
                log(dict(error=type(e).__name__, utc=now()))
                self.send_error(502)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Endpoint)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def group(names):
        for name in names:
            env = {k: v for k, v in os.environ.items() if k not in ("DEEPSEEK_API_KEY", "EVO_MODEL_KEY_FILE")}
            env.update(
                EVO_MODEL=MODEL,
                EVO_MODEL_BASE="http://127.0.0.1:%d/v1" % server.server_port,
                EVO_MODEL_KEY=secret,
                EVO_MODEL_REVISION="2026-12-28-disabled",
                EVO_START_TIMEOUT="300",
                QWENPAW_TELEMETRY_DISABLED="true",
            )
            with (wd / ("log/" + name + ".txt")).open("w") as f:
                code = subprocess.run(
                    [os.environ["HUB_PY"], "-B", "-u", str(wd / "src" / (name + ".py"))],
                    env=env,
                    stdout=f,
                    stderr=f,
                    stdin=subprocess.DEVNULL,
                    cwd=wd,
                    timeout=1000,
                ).returncode
            with lock, (wd / "log/status.txt").open("a") as s:
                s.write(name + " " + str(code) + "\n")
            if code:
                break

    try:
        with ThreadPoolExecutor(3) as pool:
            list(
                pool.map(
                    group,
                    groups or [["prompts", "repair"], ["bounded", "short"], ["replace_model", "control"]],
                )
            )
    finally:
        server.shutdown()
        server.server_close()
