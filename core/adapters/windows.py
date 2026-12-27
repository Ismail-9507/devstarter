from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

from core.adapters.base import OSAdapter, PathEditResult

_HKCU_ENV_SUBKEY = r"Environment"
_HKLM_ENV_SUBKEY = r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"
_REG_SZ = 1
_REG_EXPAND_SZ = 2


def default_backup_dir() -> Path:
    return Path.home() / ".devstarter" / "backups"


def _norm_entry(entry: str) -> str:
    expanded = os.path.expandvars(entry.strip().strip('"'))
    if not expanded:
        return ""
    return os.path.normcase(os.path.normpath(expanded))


def _split_path(raw_value: str) -> list[str]:
    return [part.strip() for part in raw_value.split(";") if part.strip()]


def _require_windows() -> None:
    if os.name != "nt":
        raise RuntimeError("WindowsAdapter can only modify the registry on Windows.")


def _read_reg_value(root: int, subkey: str, name: str) -> tuple[bool, str, int]:
    import winreg

    try:
        with winreg.OpenKey(root, subkey, 0, winreg.KEY_READ) as key:
            value, reg_type = winreg.QueryValueEx(key, name)
            return True, str(value) if value is not None else "", int(reg_type)
    except FileNotFoundError:
        return False, "", _REG_EXPAND_SZ


def _write_user_reg_value(name: str, value: str | None, reg_type: int) -> None:
    import winreg

    with winreg.CreateKeyEx(
        winreg.HKEY_CURRENT_USER, _HKCU_ENV_SUBKEY, 0, winreg.KEY_SET_VALUE
    ) as key:
        if value is None:
            try:
                winreg.DeleteValue(key, name)
            except FileNotFoundError:
                pass
        else:
            winreg.SetValueEx(key, name, 0, reg_type, value)


def broadcast_env_change() -> bool:
    """Notify Windows Explorer and new shells that environment variables changed."""
    if os.name != "nt":
        return False

    import ctypes
    from ctypes import wintypes

    hwnd_broadcast = 0xFFFF
    wm_settingchange = 0x001A
    smto_abortifhung = 0x0002

    user32 = ctypes.windll.user32
    user32.SendMessageTimeoutW.argtypes = [
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPCWSTR,
        wintypes.UINT,
        wintypes.UINT,
        ctypes.POINTER(ctypes.c_size_t),
    ]
    user32.SendMessageTimeoutW.restype = ctypes.c_ssize_t

    result = ctypes.c_size_t(0)
    ret = user32.SendMessageTimeoutW(
        hwnd_broadcast,
        wm_settingchange,
        0,
        "Environment",
        smto_abortifhung,
        5000,
        ctypes.byref(result),
    )
    return bool(ret)


def save_env_backup(
    backup_dir: Path,
    name: str,
    existed: bool,
    raw_value: str,
    reg_type: int,
) -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    safe_name = "".join(ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in name)
    path = backup_dir / f"env_{safe_name}_{stamp}.json"
    payload = {
        "schema_version": 1,
        "timestamp": datetime.now().isoformat(timespec="microseconds"),
        "scope": r"HKCU\Environment",
        "name": name,
        "existed": existed,
        "reg_type": reg_type,
        "raw_value": raw_value,
    }
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


def _merge_path_entries(
    existing_raw: str,
    dirs_to_add: list[str],
    *,
    prepend: bool = False,
) -> tuple[list[str], list[str], int]:
    """Pure helper: returns (merged_entries, added_entries, duplicates_removed)."""
    existing = _split_path(existing_raw)
    deduped: list[str] = []
    seen: set[str] = set()
    dups = 0

    for item in existing:
        norm = _norm_entry(item)
        if not norm:
            continue
        if norm in seen:
            dups += 1
            continue
        seen.add(norm)
        deduped.append(item)

    added: list[str] = []
    for raw_dir in dirs_to_add:
        cleaned = raw_dir.strip().strip('"')
        norm = _norm_entry(cleaned)
        if not norm or norm in seen:
            continue
        seen.add(norm)
        added.append(cleaned)

    if prepend:
        merged = added + deduped
    else:
        merged = deduped + added
    return merged, added, dups


class WindowsAdapter(OSAdapter):
    def __init__(self, backup_dir: Path | None = None) -> None:
        self.backup_dir = backup_dir or default_backup_dir()

    @property
    def os_name(self) -> str:
        return "windows"

    def read_path_scopes(self) -> dict[str, list[str]]:
        """Read-only split of System (HKLM) vs User (HKCU) PATH entries."""
        _require_windows()
        import winreg

        _, sys_raw, _ = _read_reg_value(
            winreg.HKEY_LOCAL_MACHINE, _HKLM_ENV_SUBKEY, "Path"
        )
        _, usr_raw, _ = _read_reg_value(
            winreg.HKEY_CURRENT_USER, _HKCU_ENV_SUBKEY, "Path"
        )
        return {
            "system": _split_path(sys_raw),
            "user": _split_path(usr_raw),
        }

    def diagnose_shadow(self, good_substr: str, bad_substr: str) -> dict[str, Any]:
        """Tell whether a PATH shadow can be fixed in User PATH or sits in System PATH."""
        scopes = self.read_path_scopes()
        g_low = good_substr.lower()
        b_low = bad_substr.lower()

        return {
            "good_in_system": [p for p in scopes["system"] if g_low in p.lower()],
            "good_in_user": [p for p in scopes["user"] if g_low in p.lower()],
            "bad_in_system": [p for p in scopes["system"] if b_low in p.lower()],
            "bad_in_user": [p for p in scopes["user"] if b_low in p.lower()],
        }

    def add_to_path(
        self,
        dirs: list[str],
        *,
        backup: bool = True,
        prepend: bool = False,
    ) -> PathEditResult:
        _require_windows()
        import winreg

        existed, raw_value, reg_type = _read_reg_value(
            winreg.HKEY_CURRENT_USER, _HKCU_ENV_SUBKEY, "Path"
        )
        if reg_type not in (_REG_SZ, _REG_EXPAND_SZ):
            reg_type = _REG_EXPAND_SZ

        merged, added, dups = _merge_path_entries(raw_value, dirs, prepend=prepend)
        if not added and dups == 0:
            return PathEditResult(
                changed=False,
                message="All requested directories are already in User PATH.",
            )

        backup_path = None
        if backup:
            backup_path = save_env_backup(
                self.backup_dir, "Path", existed, raw_value, reg_type
            )

        new_raw = ";".join(merged)
        _write_user_reg_value("Path", new_raw, reg_type)
        ok = broadcast_env_change()
        return PathEditResult(
            changed=True,
            message=f"Updated User PATH (+{len(added)} added, {dups} duplicate(s) removed).",
            backup_path=backup_path,
            added=added,
            duplicates_removed=dups,
            broadcast_ok=ok,
        )

    def move_user_path_entry_before(
        self, target_substr: str, before_substr: str, *, backup: bool = True
    ) -> PathEditResult:
        """Reorder User PATH so target_substr appears ahead of before_substr."""
        _require_windows()
        import winreg

        diag = self.diagnose_shadow(target_substr, before_substr)
        if diag["bad_in_system"] and not diag["good_in_system"]:
            return PathEditResult(
                changed=False,
                message=(
                    f"Cannot auto-reorder: '{diag['bad_in_system'][0]}' is in System PATH (HKLM), "
                    "which always takes priority over User PATH (HKCU). Move or remove it in "
                    "System Environment Variables (requires Admin)."
                ),
            )

        existed, raw_value, reg_type = _read_reg_value(
            winreg.HKEY_CURRENT_USER, _HKCU_ENV_SUBKEY, "Path"
        )
        entries = _split_path(raw_value)
        t_low = target_substr.lower()
        b_low = before_substr.lower()

        bad_indices = [i for i, e in enumerate(entries) if b_low in e.lower()]
        good_indices = [i for i, e in enumerate(entries) if t_low in e.lower()]
        if not bad_indices or not good_indices:
            return PathEditResult(
                changed=False,
                message="Both entries were not found in User PATH; no change made.",
            )

        first_bad = bad_indices[0]
        if good_indices[0] < first_bad:
            return PathEditResult(
                changed=False,
                message="Entry order is already correct in User PATH.",
            )

        moving = [entries[i] for i in good_indices]
        remaining = [e for i, e in enumerate(entries) if i not in good_indices]
        insert_at = next(
            i for i, e in enumerate(remaining) if b_low in e.lower()
        )
        reordered = remaining[:insert_at] + moving + remaining[insert_at:]

        backup_path = None
        if backup:
            backup_path = save_env_backup(
                self.backup_dir, "Path", existed, raw_value, reg_type
            )

        _write_user_reg_value("Path", ";".join(reordered), reg_type)
        ok = broadcast_env_change()
        return PathEditResult(
            changed=True,
            message=f"Moved {len(moving)} User PATH entry(s) ahead of '{before_substr}'.",
            backup_path=backup_path,
            broadcast_ok=ok,
        )

    def set_env_var(
        self,
        name: str,
        value: str,
        *,
        backup: bool = True,
    ) -> PathEditResult:
        _require_windows()
        import winreg

        existed, old_value, reg_type = _read_reg_value(
            winreg.HKEY_CURRENT_USER, _HKCU_ENV_SUBKEY, name
        )
        if existed and old_value == value:
            return PathEditResult(
                changed=False,
                message=f"{name} is already set to {value}.",
            )

        backup_path = None
        if backup:
            backup_path = save_env_backup(
                self.backup_dir, name, existed, old_value, reg_type
            )

        target_type = reg_type if existed and reg_type in (_REG_SZ, _REG_EXPAND_SZ) else _REG_SZ
        _write_user_reg_value(name, value, target_type)
        ok = broadcast_env_change()
        return PathEditResult(
            changed=True,
            message=f"Set User env var {name} = {value}.",
            backup_path=backup_path,
            broadcast_ok=ok,
        )

    def list_backups(self) -> list[Path]:
        if not self.backup_dir.is_dir():
            return []
        return sorted(self.backup_dir.glob("env_*.json"), reverse=True)

    def restore_backup(self, backup_path: Path) -> PathEditResult:
        _require_windows()
        data = json.loads(backup_path.read_text(encoding="utf-8"))
        if data.get("scope") != r"HKCU\Environment" or "name" not in data:
            return PathEditResult(
                changed=False,
                message="Invalid backup file format.",
            )

        name = str(data["name"])
        existed = bool(data.get("existed", True))
        reg_type = int(data.get("reg_type", _REG_EXPAND_SZ))
        raw_value = str(data.get("raw_value", ""))

        _write_user_reg_value(name, raw_value if existed else None, reg_type)
        ok = broadcast_env_change()
        action = "restored" if existed else "removed (did not exist previously)"
        return PathEditResult(
            changed=True,
            message=f"{name} {action} from {backup_path.name}.",
            backup_path=backup_path,
            broadcast_ok=ok,
        )

    def post_install_hook(
        self,
        tool_id: str,
        executable_path: str | None = None,
    ) -> list[str]:
        if tool_id != "java" or not executable_path:
            return []
        exe = Path(executable_path)
        if exe.parent.name.lower() != "bin":
            return []
        jdk_root = str(exe.parent.parent)
        res = self.set_env_var("JAVA_HOME", jdk_root, backup=True)
        return [res.message]