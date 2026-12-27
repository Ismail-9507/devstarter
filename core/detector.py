from __future__ import annotations

import os
import platform
import re
import subprocess
from pathlib import Path
from typing import Any

from core.models import ToolStatus

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def get_os_name() -> str:
    system = platform.system().lower()
    if system == "windows":
        return "windows"
    if system == "darwin":
        return "macos"
    return "linux"


def get_fresh_path(os_name: str | None = None) -> str:
    target_os = os_name or get_os_name()
    if target_os == "windows" and os.name == "nt":
        import winreg

        parts: list[str] = []
        reg_locations = [
            (
                winreg.HKEY_LOCAL_MACHINE,
                r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment",
            ),
            (winreg.HKEY_CURRENT_USER, r"Environment"),
        ]
        for root, subkey in reg_locations:
            try:
                with winreg.OpenKey(root, subkey) as key:
                    value, _ = winreg.QueryValueEx(key, "Path")
                    if value:
                        parts.append(os.path.expandvars(str(value)))
            except OSError:
                continue
        if parts:
            return ";".join(parts)
    return os.environ.get("PATH", "")


def _find_all_executables(binary: str, search_path: str, os_name: str) -> list[str]:
    sep = ";" if os_name == "windows" else ":"
    if os_name == "windows":
        pathext = os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD")
        exts = [e.lower() for e in pathext.split(";") if e]
        if Path(binary).suffix.lower() in exts:
            names = [binary]
        else:
            names = [binary + ext for ext in exts]
    else:
        names = [binary]

    found: list[str] = []
    seen: set[str] = set()
    for raw_dir in search_path.split(sep):
        directory = raw_dir.strip().strip('"')
        if not directory:
            continue
        for name in names:
            candidate = os.path.join(directory, name)
            if not os.path.isfile(candidate):
                continue
            if os_name != "windows" and not os.access(candidate, os.X_OK):
                continue
            norm = os.path.normcase(os.path.normpath(candidate))
            if norm not in seen:
                seen.add(norm)
                found.append(candidate)
    return found


def _match_rejected(path: str, reject_substrings: list[str]) -> str | None:
    lowered = path.lower()
    for sub in reject_substrings:
        if sub.lower() in lowered:
            return sub
    return None


def _probe_version(
    exe_path: str,
    version_args: list[str],
    version_regex: str,
) -> tuple[bool, str | None, str | None]:
    try:
        res = subprocess.run(
            [exe_path, *version_args],
            shell=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            creationflags=_CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, None, str(exc)

    combined = ((res.stdout or "") + "\n" + (res.stderr or "")).strip()
    if res.returncode != 0:
        return False, None, f"Returned exit code {res.returncode}"
    if "python was not found" in combined.lower():
        return False, None, "Microsoft Store Python alias stub"

    match = re.search(version_regex, combined)
    if match:
        return True, match.group(1), None

    first_line = combined.splitlines()[0] if combined else "unknown"
    return True, first_line[:40], None


def detect_tool(
    tool_id: str,
    tool_cfg: dict[str, Any],
    *,
    os_name: str | None = None,
    path_override: str | None = None,
) -> ToolStatus:
    target_os = os_name or get_os_name()
    name = tool_cfg.get("name", tool_id)
    detect_cfg = tool_cfg.get("detect", {})
    binary = detect_cfg.get("binary", tool_id)
    version_args = list(detect_cfg.get("version_args", ["--version"]))
    version_regex = detect_cfg.get("version_regex", r"(\d+\.\d+(?:\.\d+)?)")
    reject_substrings = list(detect_cfg.get("reject_path_substrings", []))
    fallback_paths = [
        os.path.expandvars(p)
        for p in detect_cfg.get("fallback_paths", {}).get(target_os, [])
    ]

    search_path = path_override if path_override is not None else get_fresh_path(target_os)
    candidates = _find_all_executables(binary, search_path, target_os)

    shadow_warnings: list[str] = []
    first_problem_path: str | None = None

    for candidate in candidates:
        rejected_sub = _match_rejected(candidate, reject_substrings)
        if rejected_sub is not None:
            if first_problem_path is None:
                first_problem_path = candidate
            shadow_warnings.append(f"{candidate} (matched '{rejected_sub}')")
            continue

        ok, version, err = _probe_version(candidate, version_args, version_regex)
        if ok:
            warning = None
            if shadow_warnings:
                warning = (
                    "Shadowed earlier in PATH by: "
                    + "; ".join(shadow_warnings)
                )
            return ToolStatus(
                tool_id=tool_id,
                name=name,
                installed=True,
                version=version,
                executable_path=candidate,
                conflict_warning=warning,
                is_broken=False,
            )

        if first_problem_path is None:
            first_problem_path = candidate
        shadow_warnings.append(f"{candidate} ({err})")

    # Fallback: check known install locations when missing from PATH
    for fb in fallback_paths:
        if not os.path.isfile(fb):
            continue
        ok, version, _ = _probe_version(fb, version_args, version_regex)
        if ok:
            warning = f"Found at {fb}, but this folder is missing from PATH."
            if shadow_warnings:
                warning += " Also shadowed by: " + "; ".join(shadow_warnings)
            return ToolStatus(
                tool_id=tool_id,
                name=name,
                installed=True,
                version=version,
                executable_path=fb,
                conflict_warning=warning,
                is_broken=False,
            )

    if shadow_warnings:
        return ToolStatus(
            tool_id=tool_id,
            name=name,
            installed=False,
            executable_path=first_problem_path,
            conflict_warning=(
                "Only conflicting or broken entries found: "
                + "; ".join(shadow_warnings)
            ),
            is_broken=True,
        )

    return ToolStatus(tool_id=tool_id, name=name, installed=False)


def detect_all_tools(
    catalog: dict[str, Any],
    *,
    os_name: str | None = None,
    path_override: str | None = None,
) -> list[ToolStatus]:
    return [
        detect_tool(tool_id, tool_cfg, os_name=os_name, path_override=path_override)
        for tool_id, tool_cfg in catalog["tools"].items()
    ]