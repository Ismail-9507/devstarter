from __future__ import annotations

import re

_RULES: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(r"winerror\s*4551|application control policy", re.I),
        "Windows Smart App Control blocked running an unsigned executable. "
        "Your compiler itself may be fine—either run native C/C++ in WSL2/a VM, "
        "or turn Smart App Control Off in Windows Security after reading the warning.",
    ),
    (
        re.compile(r"msys64", re.I),
        "MSYS2's folder is shadowing official Windows Python in PATH. Move "
        "C:\\msys64\\ucrt64\\bin below your Python312 entries (if it sits in System "
        "PATH, remove it there first with Admin rights).",
    ),
    (
        re.compile(r"python was not found|windowsapps", re.I),
        "Windows' fake Microsoft Store Python alias is intercepting 'python'. "
        "Install Python 3.12 and disable the python/python3 App execution aliases "
        "in Windows Settings.",
    ),
    (
        re.compile(r"cannot spawn less|unable to execute pager", re.I),
        "Your Git build (such as MinGit) omits the 'less' pager. Disable Git's "
        "pager with 'git config --global pager.diff false' or install full Git.Git.",
    ),
    (
        re.compile(r"no package found matching|no applicable installer", re.I),
        "WinGet could not find that package ID. Run 'winget source update' or verify "
        "the exact ID inside data/catalog.json.",
    ),
    (
        re.compile(r"source.*corrupt|failed to update source|could not resolve|network|timed? out|dns|failed to download", re.I),
        "Network or package-source error. Check your internet connection or run "
        "'winget source reset --force' and try again.",
    ),
    (
        re.compile(r"access is denied|permission denied|requires administrator|elevation", re.I),
        "Permission denied. Close apps locking the target folder or run with "
        "Administrator privileges (or approve the pkexec prompt on Linux).",
    ),
    (
        re.compile(r"not enough space|disk full|no space left", re.I),
        "Not enough disk space. Free up at least 2–3 GB before retrying.",
    ),
    (
        re.compile(r"cancelled by user", re.I),
        "Installation was cancelled before finishing. Safe to re-run whenever ready.",
    ),
    (
        re.compile(r"pkexec|authentication failed|dismissed", re.I),
        "Administrator prompt was dismissed or denied. Re-run and approve the prompt.",
    ),
    (
        re.compile(r"brew.*not found|executable not found:\s*brew", re.I),
        "Homebrew is not installed on macOS. Install it from brew.sh in Terminal, "
        "then click Scan Again.",
    ),
    (
        re.compile(r"no module named pip", re.I),
        "This Python build has no pip module (common with MSYS2 Python). "
        "Use official Windows Python 3.12 instead.",
    ),
    (
        re.compile(r"is not recognized as an internal or external command|executable not found", re.I),
        "Command was not found on PATH. Restart VS Code/your terminal or click Fix Python / MSYS2 Order.",
    ),
]


def explain_error(raw_text: str | None) -> str:
    text = (raw_text or "").strip()
    if not text:
        return "Step failed without detailed output. Check the raw log above."
    for pattern, explanation in _RULES:
        if pattern.search(text):
            return explanation
    first_line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    if first_line:
        return f"Unexpected error: {first_line[:160]}"
    return "Step failed with an unrecognized error. Check the raw log for details."