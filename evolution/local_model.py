"""Optional loopback-only llama.cpp supervisor. No downloads or request replay."""

import argparse
import http.client
import json
import signal
import socket
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path


def healthy(port):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        conn.request("GET", "/health")
        response = conn.getresponse()
        return response.status == 200 and json.loads(response.read(4096)).get("status") == "ok"
    except (OSError, http.client.HTTPException, ValueError, AttributeError):
        return False
    finally:
        conn.close()


def command(binary, model, alias, port, threads):
    return [
        str(Path(binary).resolve(strict=True)),
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "-m",
        str(Path(model).resolve(strict=True)),
        "-a",
        alias,
        "-c",
        "16384",
        "-b",
        "512",
        "-ub",
        "256",
        "-np",
        "1",
        "-t",
        str(min(threads, 6)),
        "-tb",
        str(threads),
        "-fa",
        "on",
        "--reasoning",
        "off",
        "--no-webui",
        "--no-warmup",
        "--cache-ram",
        "0",
        "--ctx-checkpoints",
        "0",
    ]


def supervise(args, stop):
    port = args.port
    cmd = command(args.binary, args.model, args.alias, port, args.threads)
    attempts = deque()
    while not stop.is_set():
        now = time.monotonic()
        while attempts and now - attempts[0] >= 300:
            attempts.popleft()
        if len(attempts) >= 4:
            raise RuntimeError("Local model failed four times within five minutes")
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("127.0.0.1", port))
        attempts.append(now)
        child = subprocess.Popen(cmd, stdin=subprocess.DEVNULL)
        try:
            ready, missed = False, 0
            while child.poll() is None and not stop.wait(1):
                if healthy(port):
                    if not ready:
                        print(f"model ready pid={child.pid}", flush=True)
                    ready, missed = True, 0
                else:
                    missed += 1
                    if (ready and missed >= 6) or (not ready and time.monotonic() - now > 180):
                        print("model health timeout", flush=True)
                        break
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(12)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
        if not stop.is_set():
            delay = 2 ** (len(attempts) - 1)
            print(f"model exited rc={child.returncode}, retry in {delay}s", flush=True)
            stop.wait(delay)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port", type=int, default=18227)
    p.add_argument("--binary")
    p.add_argument("--model")
    p.add_argument("--alias", default="qwen3-1.7b")
    p.add_argument("--threads", type=int, default=8)
    p.add_argument("--wait-ready", type=int, metavar="SECONDS")
    args = p.parse_args()
    if not (1 <= args.port <= 65535 and 1 <= args.threads <= 256):
        p.error("Invalid port or thread count")
    if args.wait_ready is not None:
        deadline = time.monotonic() + args.wait_ready
        while time.monotonic() < deadline:
            if healthy(args.port):
                return
            time.sleep(1)
        sys.exit("Local model not ready")
    if not (args.binary and args.model):
        p.error("--binary and --model are required")
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    supervise(args, stop)


if __name__ == "__main__":
    main()
