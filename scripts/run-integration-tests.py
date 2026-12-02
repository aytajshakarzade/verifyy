"""Run the website integration tests against a temporary local AI agent service."""
from __future__ import annotations

import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AGENT_DIR = ROOT / "agent"


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def wait_for_health(url: str, process: subprocess.Popen, timeout: int = 45) -> None:
    deadline = time.monotonic() + timeout
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Agent test prosesi dayandı (exit={process.returncode}).")
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                if response.status == 200:
                    return
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_error = exc
        time.sleep(0.25)
    raise RuntimeError(f"Test agenti başlamadı: {last_error}")


def stop(process: subprocess.Popen | None) -> None:
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=8)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=4)


def main() -> int:
    port = free_port()
    token = secrets.token_urlsafe(36)
    with tempfile.TemporaryDirectory(prefix="ai-invoice-test-") as data_dir:
        env = os.environ.copy()
        env.update({
            "FAKTURA_INTERNAL_TOKEN": token,
            "FAKTURA_AGENT_URL": f"http://127.0.0.1:{port}",
            "FAKTURA_HOST": "127.0.0.1",
            "FAKTURA_PORT": str(port),
            "FAKTURA_DATA_DIR": data_dir,
            "FAKTURA_RECORD_HISTORY": "0",
            "FAKTURA_DEMO": "1",
            "FAKTURA_JURISDICTION": "XX-TEST",
        })
        cmd = [sys.executable, "-m", "uvicorn", "webapp.app:create_app", "--factory",
               "--host", "127.0.0.1", "--port", str(port), "--no-access-log"]
        process = None
        try:
            print("AI agent test serveri başladılır...", flush=True)
            with open(os.devnull, "w", encoding="utf-8") as sink:
                process = subprocess.Popen(cmd, cwd=AGENT_DIR, env=env, stdout=sink, stderr=subprocess.STDOUT)
            wait_for_health(f"http://127.0.0.1:{port}/health", process)
            print("Website → agent inteqrasiya testləri başladılır...\n", flush=True)
            result = subprocess.run(
                [sys.executable, "-m", "unittest", "discover", "-s", "website/tests", "-v"],
                cwd=ROOT, env=env, check=False,
            )
            return int(result.returncode)
        except Exception as exc:
            print(f"Test başladılmadı: {exc}", file=sys.stderr)
            return 2
        finally:
            stop(process)


if __name__ == "__main__":
    raise SystemExit(main())
