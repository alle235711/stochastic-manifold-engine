"""
services/sniper_supervisor.py — start, stop and adopt the Intraday Sniper
runner process (Linux only).
================================================================================
The runner is the existing Sniper loop with the simulated signals,

    <venv python> -m agent.daemon --sniper T --interval D --backend none

started with start_new_session=True (its own process group: it survives a
backend restart and is adopted at the next startup), stdout/stderr in
.logs/sniper_<T>.log. It never runs inside the FastAPI process nor inside
the Elfo v2 daemon; the backend only controls it. One runner at a time:
switching ticker needs replace=True. No order is ever sent: the runner
manages simulated books and signals only (book S off: --backend none).

State on disk (backend/data/sniper/, every mutation under a filelock):
  runner.json     pidfile {pid, ticker, interval, started_utc, cmdline}
  last_exit.json  {state: stopped | crashed, ticker, interval, pid, at_utc}

Liveness: the process is the runner only if os.kill(pid, 0) succeeds, it
is not a zombie, AND /proc/<pid>/cmdline contains "agent.daemon" and
"--sniper": a reused PID is never mistaken for the runner (and is never
signalled). stop(): SIGTERM to the runner's process group, up to 30 s,
then SIGKILL. adopt() (backend startup): a live runner is adopted; an
orphan pidfile is removed and recorded as "crashed".

Popen returns as soon as the close-on-exec pipe closes, before execve has
published the new argv: /proc/<pid>/cmdline can still be empty (measured on
a sizeable share of spawns). start() therefore waits, at most EXEC_GRACE_S,
until the child is recognisable as the runner or has exited, so that its
answer (and an immediate stop) see the real state.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from filelock import FileLock

BACKEND_DIR = Path(__file__).resolve().parents[1]
DEFAULT_RUN_DIR = BACKEND_DIR / "data" / "sniper"
DEFAULT_LOG_DIR = BACKEND_DIR.parent / ".logs"
INTERVALS = ("5m", "15m")
MARKERS = ("agent.daemon", "--sniper")
EXEC_GRACE_S = 2.0          # bound on the wait for execve to publish argv


class UnsupportedPlatform(RuntimeError):
    """Process supervision needs Linux (/proc)."""


class SupervisorConflict(RuntimeError):
    """Another ticker is active and replace was not requested."""


def utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def proc_cmdline(pid: int) -> Optional[List[str]]:
    try:
        raw = Path(f"/proc/{int(pid)}/cmdline").read_bytes()
    except (OSError, ValueError):
        return None
    return [x.decode("utf-8", "replace") for x in raw.split(b"\0") if x]


def proc_state(pid: int) -> Optional[str]:
    """One-letter state of /proc/<pid>/stat (R, S, Z, ...)."""
    try:
        stat = Path(f"/proc/{int(pid)}/stat").read_text()
    except (OSError, ValueError):
        return None
    try:
        return stat.rsplit(")", 1)[1].split()[0]
    except IndexError:
        return None


def pid_exists(pid: int) -> bool:
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:                 # exists, owned by someone else
        return True
    except (OSError, ValueError):
        return False
    return True


def is_runner(pid: Optional[int]) -> bool:
    """Live, not a zombie, and its command line is the Sniper daemon."""
    if not pid or pid <= 0 or not pid_exists(pid):
        return False
    if proc_state(pid) in (None, "Z", "X"):
        return False
    cmd = proc_cmdline(pid) or []
    return all(any(m in arg for arg in cmd) for m in MARKERS)


class SniperSupervisor:
    def __init__(self, run_dir: Optional[Path] = None,
                 log_dir: Optional[Path] = None,
                 python: Optional[str] = None, cwd: Optional[Path] = None,
                 command: Optional[Callable[[str, str], List[str]]] = None,
                 stop_timeout: float = 30.0, platform: Optional[str] = None):
        self.run_dir = Path(run_dir or DEFAULT_RUN_DIR)
        self.log_dir = Path(log_dir or DEFAULT_LOG_DIR)
        self.python = python or sys.executable
        self.cwd = Path(cwd or BACKEND_DIR)
        self._command = command
        self.stop_timeout = float(stop_timeout)
        self.platform = platform or sys.platform
        self.pidfile = self.run_dir / "runner.json"
        self.exitfile = self.run_dir / "last_exit.json"
        self._flock = FileLock(str(self.pidfile) + ".lock")
        self._tlock = threading.RLock()
        self._children: Dict[int, subprocess.Popen] = {}

    # ── helpers ──────────────────────────────────────────────────────────
    @property
    def supported(self) -> bool:
        return self.platform.startswith("linux")

    def _require(self) -> None:
        if not self.supported:
            raise UnsupportedPlatform(f"process supervision needs Linux, "
                                      f"not {self.platform}")

    def command(self, ticker: str, interval: str) -> List[str]:
        if self._command is not None:
            return list(self._command(ticker, interval))
        return [self.python, "-m", "agent.daemon", "--sniper", ticker,
                "--interval", interval, "--backend", "none"]

    def log_path(self, ticker: str) -> Path:
        return self.log_dir / f"sniper_{ticker}.log"

    def _read(self, path: Path) -> Optional[Dict[str, Any]]:
        try:
            return json.loads(path.read_text())
        except (OSError, ValueError):
            return None

    def _write(self, path: Path, obj: Dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(obj, indent=2))
        os.replace(tmp, path)

    def _lock(self):
        self.run_dir.mkdir(parents=True, exist_ok=True)
        return self._flock

    def _record_exit(self, cur: Dict[str, Any], state: str) -> None:
        self._write(self.exitfile, {
            "state": state, "ticker": cur.get("ticker"),
            "interval": cur.get("interval"), "pid": cur.get("pid"),
            "at_utc": utc_iso()})

    # ── queries ──────────────────────────────────────────────────────────
    def status(self) -> Dict[str, Any]:
        cur = self._read(self.pidfile)
        last = self._read(self.exitfile)
        out: Dict[str, Any] = {"supported": self.supported,
                               "running": False, "pid": None,
                               "ticker": None, "interval": None,
                               "started_utc": None, "cmdline": None,
                               "last_exit": last}
        if cur is not None:
            out.update({k: cur.get(k) for k in ("pid", "ticker", "interval",
                                                "started_utc", "cmdline")})
            if self.supported and is_runner(cur.get("pid")):
                out["running"] = True
                out["state"] = "running"
            else:
                out["state"] = "crashed"           # orphan pidfile
        else:
            out["state"] = "crashed" if (last or {}).get("state") == \
                "crashed" else "off"
            if last:
                out["ticker"] = last.get("ticker")
                out["interval"] = last.get("interval")
        tk = out.get("ticker")
        out["log_path"] = str(self.log_path(tk)) if tk else None
        return out

    # ── control ──────────────────────────────────────────────────────────
    def start(self, ticker: str, interval: str, replace: bool = False
              ) -> Dict[str, Any]:
        self._require()
        if interval not in INTERVALS:
            raise ValueError(f"interval must be one of {INTERVALS}")
        with self._tlock, self._lock():
            cur = self._read(self.pidfile)
            if cur is not None and is_runner(cur.get("pid")):
                if cur.get("ticker") == ticker and \
                        cur.get("interval") == interval:
                    return {**self.status(), "already_running": True}
                if cur.get("ticker") != ticker and not replace:
                    raise SupervisorConflict(
                        f"{cur.get('ticker')} is active; pass replace=true "
                        f"to switch to {ticker}")
                self._terminate(cur)
                self._record_exit(cur, "stopped")
                self.pidfile.unlink(missing_ok=True)
            elif cur is not None:                 # orphan: it crashed
                self._record_exit(cur, "crashed")
                self.pidfile.unlink(missing_ok=True)
            cmd = self.command(ticker, interval)
            self.log_dir.mkdir(parents=True, exist_ok=True)
            env = {**os.environ, "PYTHONUNBUFFERED": "1"}
            with open(self.log_path(ticker), "ab") as log:
                log.write(f"\n=== {utc_iso()} start {' '.join(cmd)}\n"
                          .encode())
                log.flush()
                proc = subprocess.Popen(cmd, cwd=str(self.cwd), stdout=log,
                                        stderr=subprocess.STDOUT,
                                        stdin=subprocess.DEVNULL, env=env,
                                        start_new_session=True)
            self._children[proc.pid] = proc
            self._await_exec(proc, EXEC_GRACE_S)
            self._write(self.pidfile, {"pid": proc.pid, "ticker": ticker,
                                       "interval": interval,
                                       "started_utc": utc_iso(),
                                       "cmdline": cmd})
            self.exitfile.unlink(missing_ok=True)
        return {**self.status(), "already_running": False}

    def stop(self) -> Dict[str, Any]:
        self._require()
        with self._tlock, self._lock():
            cur = self._read(self.pidfile)
            if cur is not None:
                if is_runner(cur.get("pid")):
                    self._terminate(cur)
                self._record_exit(cur, "stopped")
                self.pidfile.unlink(missing_ok=True)
        return self.status()

    def adopt(self) -> Dict[str, Any]:
        """Backend startup: adopt a live runner, clean an orphan pidfile."""
        if not self.supported:
            return self.status()
        with self._tlock, self._lock():
            cur = self._read(self.pidfile)
            if cur is not None and not is_runner(cur.get("pid")):
                self._record_exit(cur, "crashed")
                self.pidfile.unlink(missing_ok=True)
        return {**self.status(), "adopted": self.status()["running"]}

    def _terminate(self, cur: Dict[str, Any]) -> None:
        pid = int(cur["pid"])
        child = self._children.pop(pid, None)
        if not self._signal(pid, signal.SIGTERM):
            return
        if not self._wait_gone(pid, child, self.stop_timeout):
            self._signal(pid, signal.SIGKILL)
            self._wait_gone(pid, child, 5.0)

    def _signal(self, pid: int, sig: int) -> bool:
        """Signal the runner's process group (its own session), the pid
        only if it does not lead its group; never a non-runner pid."""
        if not is_runner(pid):
            return False
        try:
            if os.getpgid(pid) == pid:
                os.killpg(pid, sig)
            else:
                os.kill(pid, sig)
        except ProcessLookupError:
            return False
        return True

    @staticmethod
    def _await_exec(proc: subprocess.Popen, timeout: float) -> None:
        """Wait until the child is recognisable as the runner (its argv is
        published in /proc) or has exited; never longer than `timeout`."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if proc.poll() is not None or is_runner(proc.pid):
                return
            time.sleep(0.005)

    @staticmethod
    def _wait_gone(pid: int, child: Optional[subprocess.Popen],
                   timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if child is not None:
                try:
                    child.wait(timeout=0.1)
                    return True
                except subprocess.TimeoutExpired:
                    continue
            if not is_runner(pid):
                return True
            time.sleep(0.1)
        return not is_runner(pid)


_SUPERVISOR: Optional[SniperSupervisor] = None


def get_supervisor() -> SniperSupervisor:
    global _SUPERVISOR
    if _SUPERVISOR is None:
        _SUPERVISOR = SniperSupervisor()
    return _SUPERVISOR


def set_supervisor(sup: Optional[SniperSupervisor]) -> None:
    """Tests: install a supervisor with temporary paths."""
    global _SUPERVISOR
    _SUPERVISOR = sup
