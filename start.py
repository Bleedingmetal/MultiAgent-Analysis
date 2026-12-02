#!/usr/bin/env python3
"""Run the whole app with one command: backend (in its own venv) and frontend.

    npm run dev          (or: python start.py / python3 start.py / ./start.sh / start.bat)

Sets the repository up first (venv, packages, data) if anything is missing, so a
fresh clone works with just this command once the API keys are in backend/.env.
A copy of this app still running from before (often an older version, left behind
after a pull or a crash) is stopped first, so the app always opens on 3000 and 8000 with
the current code. If something else holds a port, the next free port is used and printed.
Ctrl-C stops both servers. Preferred ports: BACKEND_PORT (8000), FRONTEND_PORT (3000).
"""

from __future__ import annotations

import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import getpass
import json
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"
PY = BACKEND / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def preflight() -> None:
    venv_ok = PY.exists() and subprocess.run(
        [str(PY), "-c", "import sys, tau2; assert sys.version_info >= (3, 12)"],
        capture_output=True).returncode == 0
    if not venv_ok or not (FRONTEND / "node_modules").exists() or not (shutil.which("npm") or shutil.which("npm.cmd")):
        print("Setting the repository up first (a few minutes, once).", flush=True)
        if subprocess.run([sys.executable, str(ROOT / "setup.py")]).returncode != 0:
            sys.exit("Setup did not finish; fix the message above and run again.")
    env_file = BACKEND / ".env"
    text = env_file.read_text(encoding="utf-8") if env_file.exists() else ""
    keys = {line.split("=", 1)[0]: line.split("=", 1)[1].strip()
            for line in text.splitlines() if "=" in line and not line.startswith("#")}
    if not keys.get("RUN_OWNER") and env_file.exists():
        ask_run_owner(env_file)
    if not any(k and "your-key" not in k for k in (keys.get("OPENAI_API_KEY"), keys.get("ANTHROPIC_API_KEY"))):
        print("WARNING: no OPENAI_API_KEY or ANTHROPIC_API_KEY in backend/.env; the app will open "
              "but runs will fail until a key is added.", flush=True)


def ask_run_owner(env_file: Path) -> None:
    """Ask once whose laptop this is. Runs are saved under shared-runs/<name>/ in the repo,
    so pushing shares them and the folder says who ran them."""
    default = getpass.getuser()
    print("\nYour runs are saved in shared-runs/<your name>/ and shared through git.", flush=True)
    try:
        name = input(f"Your name (Enter for '{default}'): ").strip() if sys.stdin.isatty() else ""
    except EOFError:
        name = ""
    name = name or default
    text = env_file.read_text(encoding="utf-8")
    lines = [line for line in text.splitlines() if not line.startswith("RUN_OWNER=")]
    lines.append(f"RUN_OWNER={name}")
    env_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Saved RUN_OWNER={name} in backend/.env (change it there any time).\n", flush=True)


def listening(port: int) -> bool:
    """True if something already answers on the port. A connect test, not a bind
    test: on Windows a bind can succeed on a port another server is using."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


def _ours(port: int) -> bool:
    """True if what answers on the port is a copy of this app (any version), not something else."""
    try:
        if port == int(os.environ.get("BACKEND_PORT", "8000")):
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=2) as r:
                body = json.loads(r.read().decode("utf-8", "replace"))
            return body.get("status") == "ok" and "providers" in body
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as r:
            return "MassMutual" in r.read(20000).decode("utf-8", "replace")
    except Exception:
        return False


def _port_pids(port: int) -> set[int]:
    """Processes listening on the port (best effort, no extra packages)."""
    pids: set[int] = set()
    try:
        if os.name == "nt":
            out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True).stdout
            for line in out.splitlines():
                parts = line.split()
                if len(parts) >= 5 and parts[3].upper() == "LISTENING" and parts[1].endswith(f":{port}"):
                    pids.add(int(parts[4]))
        else:
            out = subprocess.run(["lsof", "-ti", f"tcp:{port}", "-sTCP:LISTEN"], capture_output=True, text=True).stdout
            pids.update(int(x) for x in out.split() if x.isdigit())
    except (OSError, ValueError):
        pass
    pids.discard(0)
    return pids


def stop_leftover(port: int) -> None:
    """Stop an earlier copy of this app that still holds the port. On Windows a reloader's
    worker can outlive its parent and keep answering with old code."""
    if not listening(port) or not _ours(port):
        return
    pids = _port_pids(port)
    if not pids:
        return
    print(f"An earlier copy of the app is still running on port {port}; stopping it.", flush=True)
    for pid in pids:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
        else:
            try:
                os.kill(pid, signal.SIGTERM)
            except (ProcessLookupError, PermissionError):
                pass
    for _ in range(20):
        if not listening(port):
            return
        time.sleep(0.25)


def free_port(preferred: int) -> int:
    """`preferred` if nothing listens on it, else the next free port above it."""
    for port in range(preferred, preferred + 50):
        if not listening(port):
            return port
    sys.exit(f"No free port near {preferred}")


def pump(prefix: str, proc: subprocess.Popen) -> None:
    for line in proc.stdout:  # type: ignore[union-attr]
        sys.stdout.write(f"[{prefix}] {line}")
        sys.stdout.flush()


def spawn(cmd: list[str], cwd: Path, env: dict) -> subprocess.Popen:
    kw: dict = {}
    if os.name != "nt":
        kw["start_new_session"] = True  # own process group, so npm's children die with it
    return subprocess.Popen(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace", **kw)


def stop(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
        return
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        proc.wait(timeout=5)
    except (ProcessLookupError, subprocess.TimeoutExpired):
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except ProcessLookupError:
            pass


def portable_node_dirs() -> list[Path]:
    """bin directories of any portable Node that setup.py put under .tools/."""
    out = []
    for d in sorted((ROOT / ".tools").glob("node-v*"), reverse=True):
        bin_dir = d if os.name == "nt" else d / "bin"
        if (bin_dir / ("node.exe" if os.name == "nt" else "node")).exists():
            out.append(bin_dir)
    return out


def main() -> int:
    # Next.js and uvicorn print Unicode symbols; a cp1252 console must not kill the log threads
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    for d in portable_node_dirs():
        os.environ["PATH"] = str(d) + os.pathsep + os.environ.get("PATH", "")
    preflight()
    npm = shutil.which("npm") or shutil.which("npm.cmd")
    if not npm:
        sys.exit("npm not found; install Node.js from https://nodejs.org/")
    for port in (int(os.environ.get("BACKEND_PORT", "8000")), int(os.environ.get("FRONTEND_PORT", "3000"))):
        stop_leftover(port)
    backend_port = free_port(int(os.environ.get("BACKEND_PORT", "8000")))
    frontend_port = free_port(int(os.environ.get("FRONTEND_PORT", "3000")))
    for name, want, got in (("backend", os.environ.get("BACKEND_PORT", "8000"), backend_port),
                            ("frontend", os.environ.get("FRONTEND_PORT", "3000"), frontend_port)):
        if int(want) != got:
            print(f"Port {want} is in use (another copy running?); {name} will use {got}.", flush=True)
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8",
           "NEXT_PUBLIC_API_URL": f"http://localhost:{backend_port}"}
    # --reload-dir app: only our code triggers a restart, not files the benchmark
    # packages write inside the venv. --timeout-graceful-shutdown: on a reload, stop waiting
    # for open browser connections after 3s. scripts.serve is uvicorn with a reload that
    # works on Windows (no console-wide Ctrl+C, no endless wait; see that file).
    backend = spawn([str(PY), "-m", "scripts.serve", "app.main:app", "--reload", "--reload-dir", "app",
                     "--timeout-graceful-shutdown", "3",
                     "--port", str(backend_port)], BACKEND, env)
    frontend = spawn([npm, "run", "dev", "--", "--port", str(frontend_port)], FRONTEND, env)
    for name, proc in (("backend", backend), ("frontend", frontend)):
        threading.Thread(target=pump, args=(name, proc), daemon=True).start()
    print(f"\nApp: http://localhost:{frontend_port}   API: http://localhost:{backend_port}/api/health"
          "   (Ctrl-C stops both)\n", flush=True)
    try:
        while backend.poll() is None and frontend.poll() is None:
            threading.Event().wait(1)
        if backend.poll() is not None:
            print(f"\nbackend exited with code {backend.returncode}", flush=True)
        if frontend.poll() is not None:
            print(f"\nfrontend exited with code {frontend.returncode}", flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        print("\nStopping...", flush=True)
        stop(frontend)
        stop(backend)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
