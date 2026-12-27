from __future__ import annotations

import os
import queue
import signal
import subprocess
import threading
import time
from collections import deque
from typing import Callable

from core.models import StepResult

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_CREATE_NEW_PROCESS_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)


def _kill_process_tree(proc: subprocess.Popen[str]) -> None:
    if proc.poll() is not None:
        return
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                creationflags=_CREATE_NO_WINDOW,
            )
        except Exception:
            proc.kill()
    else:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except Exception:
            proc.kill()


def _stream_reader(
    pipe,
    stream_name: str,
    out_queue: queue.Queue[tuple[str, str | None]],
) -> None:
    try:
        for raw_line in iter(pipe.readline, ""):
            out_queue.put((stream_name, raw_line))
    except (OSError, ValueError):
        pass
    finally:
        out_queue.put((stream_name, None))
        try:
            pipe.close()
        except OSError:
            pass


def run_command(
    command: list[str],
    *,
    label: str | None = None,
    on_line: Callable[[str], None] | None = None,
    timeout: int = 600,
    cancel_event: threading.Event | None = None,
    env: dict[str, str] | None = None,
    cwd: str | None = None,
) -> StepResult:
    step_label = label or (" ".join(command) if command else "Empty command")
    if not command:
        return StepResult(
            step_label=step_label,
            command=[],
            success=False,
            return_code=None,
            error_hint="No command provided.",
        )

    popen_kwargs: dict = {
        "shell": False,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "stdin": subprocess.DEVNULL,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "bufsize": 1,
        "cwd": cwd,
        "env": {**os.environ, **env} if env else None,
    }
    if os.name == "nt":
        popen_kwargs["creationflags"] = _CREATE_NO_WINDOW | _CREATE_NEW_PROCESS_GROUP
    else:
        popen_kwargs["start_new_session"] = True

    try:
        proc = subprocess.Popen(command, **popen_kwargs)
    except FileNotFoundError:
        return StepResult(
            step_label=step_label,
            command=list(command),
            success=False,
            return_code=None,
            error_hint=f"Executable not found: {command[0]}",
        )
    except OSError as exc:
        return StepResult(
            step_label=step_label,
            command=list(command),
            success=False,
            return_code=None,
            error_hint=f"Failed to launch command: {exc}",
        )

    out_queue: queue.Queue[tuple[str, str | None]] = queue.Queue()
    stdout_tail: deque[str] = deque(maxlen=40)
    stderr_tail: deque[str] = deque(maxlen=40)

    t_out = threading.Thread(
        target=_stream_reader, args=(proc.stdout, "stdout", out_queue), daemon=True
    )
    t_err = threading.Thread(
        target=_stream_reader, args=(proc.stderr, "stderr", out_queue), daemon=True
    )
    t_out.start()
    t_err.start()

    open_streams = 2
    timed_out = False
    cancelled = False
    deadline = time.monotonic() + timeout

    def _drain() -> None:
        nonlocal open_streams
        while True:
            try:
                stream_name, raw_line = out_queue.get_nowait()
            except queue.Empty:
                break
            if raw_line is None:
                open_streams -= 1
                continue
            cleaned = raw_line.rstrip("\r\n")
            if not cleaned.strip():
                continue
            if stream_name == "stdout":
                stdout_tail.append(cleaned)
            else:
                stderr_tail.append(cleaned)
            if on_line is not None:
                on_line(cleaned)

    while proc.poll() is None:
        _drain()
        if cancel_event is not None and cancel_event.is_set():
            cancelled = True
            _kill_process_tree(proc)
            break
        if time.monotonic() >= deadline:
            timed_out = True
            _kill_process_tree(proc)
            break
        time.sleep(0.05)

    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        _kill_process_tree(proc)

    # Drain remaining buffered lines briefly without hanging on detached children
    drain_deadline = time.monotonic() + 2.0
    while open_streams > 0 and time.monotonic() < drain_deadline:
        _drain()
        time.sleep(0.02)
    _drain()

    rc = proc.returncode
    if cancelled:
        return StepResult(
            step_label=step_label,
            command=list(command),
            success=False,
            return_code=rc,
            stdout_tail="\n".join(stdout_tail),
            stderr_tail="\n".join(stderr_tail),
            error_hint="Cancelled by user.",
            cancelled=True,
        )
    if timed_out:
        return StepResult(
            step_label=step_label,
            command=list(command),
            success=False,
            return_code=rc,
            stdout_tail="\n".join(stdout_tail),
            stderr_tail="\n".join(stderr_tail),
            error_hint=f"Command timed out after {timeout} seconds.",
            timed_out=True,
        )

    return StepResult(
        step_label=step_label,
        command=list(command),
        success=(rc == 0),
        return_code=rc,
        stdout_tail="\n".join(stdout_tail),
        stderr_tail="\n".join(stderr_tail),
        error_hint=None if rc == 0 else f"Exited with code {rc}.",
    )