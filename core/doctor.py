from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

from core.detector import get_fresh_path
from core.models import SmokeTestResult, ToolStatus

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _env_with_bin(bin_dir: Path) -> dict[str, str]:
    env = os.environ.copy()
    fresh = get_fresh_path()
    env["PATH"] = f"{bin_dir}{os.pathsep}{fresh}"
    return env


def _run_step(
    cmd: list[str],
    *,
    cwd: str,
    env: dict[str, str],
    timeout: int = 30,
) -> tuple[bool, str, str]:
    try:
        res = subprocess.run(
            cmd,
            shell=False,
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=_CREATE_NO_WINDOW,
        )
    except subprocess.TimeoutExpired:
        return False, "", f"Timed out after {timeout}s"
    except OSError as exc:
        return False, "", str(exc)

    return res.returncode == 0, (res.stdout or "").strip(), (res.stderr or "").strip()


def run_smoke_test(status: ToolStatus) -> SmokeTestResult:
    if not status.installed or not status.executable_path:
        return SmokeTestResult(
            tool_id=status.tool_id,
            passed=False,
            error_hint="Tool is not installed or is currently broken.",
        )

    exe = Path(status.executable_path)
    if not exe.is_file():
        return SmokeTestResult(
            tool_id=status.tool_id,
            passed=False,
            error_hint=f"Executable missing on disk: {exe}",
        )

    env = _env_with_bin(exe.parent)

    if status.tool_id == "gcc":
        with tempfile.TemporaryDirectory(prefix="devstarter_c_") as tmp:
            src = Path(tmp) / "hello.c"
            out_bin = Path(tmp) / ("hello.exe" if os.name == "nt" else "hello")
            src.write_text(
                '#include <stdio.h>\nint main(void) { printf("OK\\n"); return 0; }\n',
                encoding="utf-8",
            )
            ok, out, err = _run_step(
                [str(exe), str(src), "-o", str(out_bin)], cwd=tmp, env=env, timeout=30
            )
            if not ok:
                return SmokeTestResult(
                    tool_id="gcc",
                    passed=False,
                    output=err or out,
                    error_hint="GCC failed to compile test program.",
                )
            ok, out, err = _run_step([str(out_bin)], cwd=tmp, env=env, timeout=10)
            passed = ok and out == "OK"
            return SmokeTestResult(
                tool_id="gcc",
                passed=passed,
                output=out or err,
                error_hint=None if passed else "Compiled C binary did not print OK.",
            )

    if status.tool_id == "java":
        with tempfile.TemporaryDirectory(prefix="devstarter_java_") as tmp:
            src = Path(tmp) / "Hello.java"
            src.write_text(
                'public class Hello {\n'
                '    public static void main(String[] args) {\n'
                '        System.out.println("OK");\n'
                '    }\n'
                '}\n',
                encoding="utf-8",
            )
            ok, out, err = _run_step(
                [str(exe), str(src)], cwd=tmp, env=env, timeout=30
            )
            if not ok:
                return SmokeTestResult(
                    tool_id="java",
                    passed=False,
                    output=err or out,
                    error_hint="javac failed to compile test class.",
                )
            java_name = "java.exe" if os.name == "nt" else "java"
            sibling_java = exe.parent / java_name
            java_cmd = str(sibling_java) if sibling_java.is_file() else java_name
            ok, out, err = _run_step(
                [java_cmd, "-cp", tmp, "Hello"], cwd=tmp, env=env, timeout=15
            )
            passed = ok and out == "OK"
            return SmokeTestResult(
                tool_id="java",
                passed=passed,
                output=out or err,
                error_hint=None if passed else "java failed to execute Hello.class.",
            )

    if status.tool_id == "python":
        with tempfile.TemporaryDirectory(prefix="devstarter_py_") as tmp:
            ok, out, err = _run_step(
                [str(exe), "-c", "print('OK')"], cwd=tmp, env=env, timeout=10
            )
            passed = ok and out == "OK"
            return SmokeTestResult(
                tool_id="python",
                passed=passed,
                output=out or err,
                error_hint=None if passed else "Python failed to run a basic script.",
            )

    if status.tool_id == "git":
        with tempfile.TemporaryDirectory(prefix="devstarter_git_") as tmp:
            ok, out, err = _run_step(
                [str(exe), "--version"], cwd=tmp, env=env, timeout=10
            )
            passed = ok and "git version" in out.lower()
            return SmokeTestResult(
                tool_id="git",
                passed=passed,
                output=out or err,
                error_hint=None if passed else "Git did not return a version string.",
            )

    if status.tool_id == "vscode":
        with tempfile.TemporaryDirectory(prefix="devstarter_code_") as tmp:
            ok, out, err = _run_step(
                [str(exe), "--version"], cwd=tmp, env=env, timeout=15
            )
            first_line = out.splitlines()[0] if out else ""
            passed = ok and bool(first_line)
            return SmokeTestResult(
                tool_id="vscode",
                passed=passed,
                output=first_line or err,
                error_hint=None if passed else "VS Code CLI did not respond cleanly.",
            )

    return SmokeTestResult(
        tool_id=status.tool_id,
        passed=False,
        error_hint=f"No smoke test defined for '{status.tool_id}'.",
    )


def run_all_smoke_tests(statuses: list[ToolStatus]) -> list[SmokeTestResult]:
    return [run_smoke_test(status) for status in statuses]