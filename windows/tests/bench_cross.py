"""Cross-process loopback benchmark: host and client run as separate Python processes."""
from __future__ import annotations

import argparse
import json
import socket
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def wait_port(port: int, timeout: float = 8.0) -> bool:
    deadline = time.perf_counter() + timeout
    while time.perf_counter() < deadline:
        sock = socket.socket()
        sock.settimeout(0.2)
        try:
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                return True
        finally:
            sock.close()
        time.sleep(0.05)
    return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=18860)
    parser.add_argument("--codec", default="h264")
    parser.add_argument("--fps", type=int, default=120)
    parser.add_argument("--quality", default="high")
    parser.add_argument("--resolution", default="native")
    parser.add_argument("--seconds", type=float, default=5.0)
    parser.add_argument("--json", default="")
    args = parser.parse_args()
    host = subprocess.Popen(
        [
            sys.executable, str(HERE / "bench_host.py"),
            "--port", str(args.port), "--fps", str(args.fps),
            "--codec", args.codec, "--quality", args.quality,
            "--resolution", args.resolution,
        ],
        cwd=str(HERE.parent),
    )
    try:
        if not wait_port(args.port):
            raise RuntimeError("bench host did not start")
        proc = subprocess.run(
            [
                sys.executable, str(HERE / "bench_client_proc.py"),
                "--port", str(args.port), "--fps", str(args.fps),
                "--codec", args.codec, "--quality", args.quality,
                "--resolution", args.resolution, "--seconds", str(args.seconds),
            ],
            cwd=str(HERE.parent),
            capture_output=True,
            text=True,
            timeout=max(30.0, args.seconds + 20.0),
        )
        lines = [line for line in (proc.stdout or "").splitlines() if line.strip()]
        result = json.loads(lines[-1]) if lines else {"error": proc.stderr[-500:]}
        result.update({"codec": args.codec, "resolution": args.resolution, "fps_mode": args.fps})
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if args.json:
            Path(args.json).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    finally:
        try:
            host.terminate()
            host.wait(timeout=5)
        except Exception:
            try:
                host.kill()
            except Exception:
                pass


if __name__ == "__main__":
    main()
