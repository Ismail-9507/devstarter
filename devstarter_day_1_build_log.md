# DevStarter — Day 1 Build Log

**Date:** December 28, 2026  
**Platform:** Windows 11 Home Single Language (Version 26H2, OS Build `26300.10253`)  
**Stack:** Python 3.12.10 · PySide6 (Qt 6) · WinGet · Standard Library (`subprocess`, `winreg`, `threading`, `ctypes`)  
**Status:** First working desktop GUI prototype launched and verified end-to-end ✅

---

## 🎯 Goal for Day 1
Go from an empty repository to a working, preview-first **DevStarter** desktop application capable of:
1. Detecting installed coding tools (`gcc`, `java`, `python`, `git`, `vscode`) using fresh Registry `PATH` reads.
2. Catching real-world `PATH` shadowing bugs (e.g., MSYS2 Python overriding official Python 3.12, Windows Store alias stubs).
3. Safely managing Windows User `PATH` (`HKCU\Environment`) with JSON backups and `WM_SETTINGCHANGE` broadcasting.
4. Running isolated temporary "Hello World" smoke tests via a Doctor module.
5. Launching a dark-mode 4-tab PySide6 GUI wizard with live streaming logs and non-blocking worker threads.

---

## ✅ What Was Built Today

### 1. Core Architecture & Data-Driven Catalog
- **`core/models.py`** — Dataclasses for `ToolStatus`, `InstallStep`, `InstallPlan`, `StepResult`, and `SmokeTestResult`.
- **`data/catalog.json` & `core/catalog.py`** — Verified WinGet IDs (`MSYS2.MSYS2`, `EclipseAdoptium.Temurin.21.JDK`, `Python.Python.3.12`, `Git.Git`, `Microsoft.VisualStudioCode`) and preset plan builder (`College Starter`).
- **`core/runner.py`** — Safe `subprocess.Popen` runner (`shell=False`, UTF-8 safe, streaming output, timeout, and process-tree kill on cancel).
- **`core/detector.py`** — Fresh Registry `PATH` scanner that detects version, executable path, missing tools, and shadowing conflicts ordered ahead of valid binaries.

### 2. Windows Safety Adapter & Smoke-Test Doctor
- **`core/adapters/base.py`** — Abstract OS adapter interface for future Linux and macOS support.
- **`core/adapters/windows.py`** — Direct `winreg` editor for `HKCU\Environment` (avoids `setx` 1,024-char truncation), preserves `REG_EXPAND_SZ`, writes timestamped JSON snapshots to `~/.devstarter/backups/`, broadcasts `WM_SETTINGCHANGE`, and distinguishes System (`HKLM`) vs. User (`HKCU`) `PATH` conflicts.
- **`core/doctor.py`** — Isolated temp-folder smoke tests that actually compile and run C (`hello.c`) and Java (`Hello.java`), run a Python print check, and verify Git and VS Code CLI responsiveness.

### 3. PySide6 Desktop GUI
- **`ui/error_parser.py`** — Plain-English error translator covering `WinError 4551` (Smart App Control), `msys64` shadowing, `WindowsApps` Python alias, MinGit `less` pager error, network/permission issues, and more.
- **`ui/worker.py`** — Non-blocking `QThread` workers (`ScanWorker`, `DoctorWorker`, `InstallWorker`) with live log streaming and cancellation support.
- **`ui/main_window.py` & `app.py`** — 4-tab dark-themed wizard:
  1. **System Check:** Live table showing `OK` / `WARN` / `BROKEN` / `MISSING`, version, path, and conflict notes.
  2. **Presets & Tools:** Starter pack selector with smart skip for already-installed tools and optional VS Code extensions.
  3. **Dry-Run Preview:** Exact commands and `PATH`/env updates shown before anything executes.
  4. **Progress & Doctor:** Streaming log viewer, progress bar, plain-English error tips, and Doctor smoke-test report.

---

## 🐛 Real-World Issues Found & Solved

| Issue | Root Cause | Fix |
|---|---|---|
| `python` resolved to `3.14.7` outside `.venv` | `C:\msys64\ucrt64\bin` was in **System `Path` (`HKLM`)**, which always overrides **User `Path` (`HKCU`)** | Removed `C:\msys64\ucrt64\bin` from System `Path` and placed it **below** both `Python312` entries in User `Path`. Global `python --version` is now `3.12.10` while `gcc --version` remains `16.2.0`. |
| `[WinError 4551]` on `gcc` smoke test | Windows 11 **Smart App Control** blocked running the unsigned compiled `hello.exe` (even though `gcc` compiled cleanly with `rc: 0`) | Verified Windows 11 Version 26H2 (`26300.10253`) supports toggling Smart App Control safely, switched it Off for local native C/C++ development, and added a plain-English `WinError 4551` rule in `ui/error_parser.py`. |
| `git diff` failed with `cannot spawn less` | Machine uses `Git.MinGit`, which omits the `less` pager | Disabled pager in Git config (`pager.diff/log/show = false`) and added a rule for it in `ui/error_parser.py`. |
| PowerShell 5.1 quote-escaping `SyntaxError` | PowerShell doesn't treat `\"` as an escape inside double-quoted strings | Switched inline Python one-liners to single quotes inside double quotes. |

---

## 🧪 Verification Results

- **GUI Launch (`python app.py`):** All 4 tabs rendered smoothly without freezing.
- **System Check:**
  - `C/C++ (GCC & GDB)` — `[OK]` `v16.2.0` (`C:\msys64\ucrt64\bin\gcc.exe`)
  - `Java (Eclipse Temurin JDK 21)` — `[OK]` `v21.0.13`
  - `Python 3.12` — `[OK]` `v3.12.10`
  - `Git` — `[OK]` `v2.56.1`
  - `Visual Studio Code` — `[OK]` `v1.151.1`
- **Dry-Run Preview & Install:** Successfully skipped already-installed tools and installed `formulahendry.code-runner` (`v0.12.2`) cleanly in-app.
- **Doctor Smoke-Test Report:** `100%` — `gcc`, `java`, `python`, `git`, and `vscode` all passed `[PASS]`.

---

## 📝 Git Checkpoints (Branch: `main`)

- `677386f` — `chore: initial project scaffold, gitignore, and requirements`
- `f9ee2af` — `feat: add data-driven tool catalog and plan builder`
- `be45d5d` — `feat: add safe subprocess runner and fresh-PATH tool detector`
- `2bf2cf0` — `feat: add safe Windows PATH adapter and Hello World smoke-test doctor`
- `4a917a0` — `feat: update core dataclasses`
- *(Next commit before sleep)* — `feat: add PySide6 GUI wizard, worker threads, and error parser`

---

## ⏭️ Next Up (Day 2)
1. Commit the GUI files (`app.py`, `ui/error_parser.py`, `ui/worker.py`, `ui/main_window.py`) and this log.
2. Add Linux (`core/adapters/linux.py`) and macOS (`core/adapters/macos.py`) adapters.
3. Write unit tests (`tests/test_detector.py`).
4. Add packaging configs (`installer/devstarter.iss` and `.github/workflows/build.yml`).
5. Small UI polish: remove stray ampersand rendering glitches in tab/group titles (Qt treats `&` as a keyboard mnemonic unless escaped as `&&`).