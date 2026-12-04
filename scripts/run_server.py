"""Dashboard server entry point for the scheduler (at logon, no console window).

Writes output to data/logs/server.log. Exits quietly when the port is already in use, so a second
start (a manual run, another logon) does not disturb the running server.
"""
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
import os
from pathlib import Path
import socket
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from opinion.server import serve  # noqa: E402

PORT = 8765
LOG = ROOT / "data" / "logs" / "server.log"


def port_in_use(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def run():
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as out, redirect_stdout(out), redirect_stderr(out):
        stamp = datetime.now().isoformat(timespec="seconds")
        if port_in_use(PORT):
            print(f"{stamp} 이미 {PORT} 포트에서 서버가 실행 중이라 종료합니다.", flush=True)
            return 0
        print(f"{stamp} 서버 시작", flush=True)
        serve(PORT)
    return 0


if __name__ == "__main__":
    sys.exit(run())
