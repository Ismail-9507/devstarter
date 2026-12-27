from __future__ import annotations

import sys

from core.catalog import load_catalog
from core.detector import detect_all_tools, get_os_name
from core.runner import run_command


def main() -> None:
    print(f"OS detected : {get_os_name()}")
    print(f"App Python  : {sys.executable}\n")

    catalog = load_catalog()
    print("=== Tool Scan (Fresh System/User PATH) ===")
    for status in detect_all_tools(catalog):
        if status.installed and status.conflict_warning:
            badge = "WARN   "
        elif status.installed:
            badge = "OK     "
        elif status.is_broken:
            badge = "BROKEN "
        else:
            badge = "MISSING"

        ver = status.version or "-"
        path = status.executable_path or "-"
        print(f"[{badge}] {status.name:<30} v{ver:<10} {path}")
        if status.conflict_warning:
            print(f"          -> {status.conflict_warning}")

    print("\n=== Runner Streaming Smoke Test ===")
    result = run_command(
        [sys.executable, "-c", "print('line 1'); print('line 2')"],
        label="runner self-test",
        on_line=lambda line: print(f"  [stream] {line}"),
        timeout=15,
    )
    print(f"Result: success={result.success}, rc={result.return_code}")


if __name__ == "__main__":
    main()