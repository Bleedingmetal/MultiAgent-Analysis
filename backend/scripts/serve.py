"""Run uvicorn, with a reload that works on Windows.

    python -m scripts.serve app.main:app --reload --reload-dir app --port 8000

Takes uvicorn's own command-line options. On Windows, uvicorn (0.54) reloads by sending
a Ctrl+C and then waiting, with no time limit, for the old worker to exit. Two problems:

- A worker started without a console of its own (start.py pipes its output) often never
  gets the Ctrl+C, so after a code change the reload sat on "Reloading..." forever while
  the old worker kept serving the old code.
- A Ctrl+C on Windows goes to every process on the console, not just the worker: it can
  stop start.py, the frontend, or the terminal that launched them.

Here a reload on Windows ends the old worker directly (as uvicorn does on Mac and Linux,
where it sends SIGTERM) and starts the new one. Like any reload, it cuts off a run that is
in progress. Elsewhere nothing changes.
"""

from __future__ import annotations

import sys


def _restart(self) -> None:
    from uvicorn._subprocess import get_subprocess

    self.process.terminate()
    self.process.join(10)
    if self.process.is_alive():
        print("[reload] the old worker did not stop.", flush=True)
    self.process = get_subprocess(config=self.config, target=self.target, sockets=self.sockets)
    self.process.start()


def patch_reload() -> bool:
    """Use the direct restart on Windows. False (uvicorn left as it is) off Windows, or when
    this uvicorn's reloader isn't the one this was written against."""
    if sys.platform != "win32":
        return False
    try:
        from uvicorn._subprocess import get_subprocess  # noqa: F401
        from uvicorn.supervisors.basereload import BaseReload
    except ImportError:
        return False
    if not callable(getattr(BaseReload, "restart", None)):
        return False
    BaseReload.restart = _restart
    return True


def main() -> None:
    patch_reload()
    from uvicorn.main import main as uvicorn_main

    uvicorn_main()


if __name__ == "__main__":
    main()
