#!/usr/bin/env bash
# Linux-only test helper. The network namespace must be new and have only lo.
# Raise lo there and drop all capabilities before running the specified test.
set -euo pipefail
cd "$(dirname "$(realpath "$0")")/../.."
: "${HUB_PY:?Set HUB_PY to your Hub Python absolute path}"
case "${1:-runtime}" in
  runtime) set -- "$HUB_PY" -B -m evolution.tests.runtime_trace ;;
  browser) set -- "${BROWSER_PY:-python}" -B -m evolution.tests.daily_browser ;;
  unit) set -- "$HUB_PY" -B -m unittest discover -s evolution/tests -t . -p 'test*.py' ;;
  acceptance) set -- "$HUB_PY" -B -m evolution.tests.acceptance ;;
  *) echo 'Expected runtime, browser, unit or acceptance' >&2; exit 2 ;;
esac
export QWENPAW_TELEMETRY_DISABLED=true PIP_NO_INDEX=1 UV_OFFLINE=1 HF_HUB_OFFLINE=1
exec unshare --user --map-current-user --keep-caps --net -- "$HUB_PY" -I -B -c '
import fcntl, os, socket, struct, sys
with open("/proc/net/dev") as interfaces:
    names = {line.split(":")[0].strip() for line in interfaces.readlines()[2:]}
if names != {"lo"}:
    raise SystemExit("Only an isolated loopback interface is expected")
with socket.socket() as sock:
    fmt = "16sH22x"
    raw = fcntl.ioctl(sock, 0x8913, struct.pack(fmt, b"lo", 0))
    fcntl.ioctl(sock, 0x8914, struct.pack(fmt, b"lo", struct.unpack(fmt, raw)[1] | 1))
    sock.bind(("127.0.0.1", 0))
print("Network namespace verified (only lo)", file=sys.stderr, flush=True)
os.execvp("setpriv", ["setpriv", "--ambient-caps=-all", "--inh-caps=-all",
                      "--bounding-set=-all", "--", *sys.argv[1:]])
' "$@"
