from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from core.models import InstallPlan, InstallStep

SUPPORTED_OS = {"windows", "macos", "linux"}
SUPPORTED_LINUX_PM = {"apt", "dnf", "pacman"}


def default_catalog_path() -> Path:
    bundle_dir = getattr(sys, "_MEIPASS", None)
    base = Path(bundle_dir) if bundle_dir else Path(__file__).resolve().parent.parent
    return base / "data" / "catalog.json"


def load_catalog(catalog_path: Path | None = None) -> dict[str, Any]:
    path = catalog_path or default_catalog_path()
    with path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    if "tools" not in data or "presets" not in data:
        raise ValueError("Invalid catalog.json: missing 'tools' or 'presets' key.")
    return data


def get_tool(catalog: dict[str, Any], tool_id: str) -> dict[str, Any]:
    if tool_id not in catalog["tools"]:
        raise KeyError(f"Unknown tool_id: {tool_id}")
    return catalog["tools"][tool_id]


def get_presets(catalog: dict[str, Any]) -> dict[str, Any]:
    return catalog["presets"]


def build_install_plan(
    catalog: dict[str, Any],
    preset_id: str,
    os_name: str,
    linux_pm: str | None = None,
    selected_tools: list[str] | None = None,
) -> InstallPlan:
    if os_name not in SUPPORTED_OS:
        raise ValueError(f"Unsupported OS '{os_name}'. Expected one of {SUPPORTED_OS}.")
    if preset_id not in catalog["presets"]:
        raise KeyError(f"Unknown preset_id: {preset_id}")

    preset = catalog["presets"][preset_id]
    tool_ids = selected_tools if selected_tools is not None else preset["tools"]
    steps: list[InstallStep] = []

    for tool_id in tool_ids:
        tool = get_tool(catalog, tool_id)
        if os_name in ("windows", "macos"):
            os_cfg = tool.get(os_name, {})
            for raw in os_cfg.get("steps", []):
                steps.append(
                    InstallStep(
                        tool_id=tool_id,
                        label=raw["label"],
                        command=list(raw["command"]),
                        env_add_path=list(raw.get("env_add_path", [])),
                        env_set=dict(raw.get("env_set", {})),
                        requires_admin=bool(raw.get("requires_admin", False)),
                    )
                )
        else:
            pm = linux_pm or "apt"
            if pm not in SUPPORTED_LINUX_PM:
                raise ValueError(f"Unsupported Linux package manager: {pm}")
            linux_cfg = tool.get("linux", {})
            cmd = linux_cfg.get(pm)
            if cmd:
                steps.append(
                    InstallStep(
                        tool_id=tool_id,
                        label=f"Install {tool['name']} via {pm}",
                        command=["pkexec", *cmd],
                        requires_admin=True,
                    )
                )

    return InstallPlan(
        preset_id=preset_id,
        preset_name=preset["name"],
        steps=steps,
        vscode_extensions=list(preset.get("vscode_extensions", [])),
        notes=list(preset.get("notes", [])),
    )