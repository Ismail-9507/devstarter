from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class ToolStatus:
    tool_id: str
    name: str
    installed: bool
    version: Optional[str] = None
    executable_path: Optional[str] = None
    conflict_warning: Optional[str] = None
    is_broken: bool = False


@dataclass
class InstallStep:
    tool_id: str
    label: str
    command: list[str]
    env_add_path: list[str] = field(default_factory=list)
    env_set: dict[str, str] = field(default_factory=dict)
    requires_admin: bool = False


@dataclass
class InstallPlan:
    preset_id: str
    preset_name: str
    steps: list[InstallStep] = field(default_factory=list)
    vscode_extensions: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass
class StepResult:
    step_label: str
    command: list[str]
    success: bool
    return_code: Optional[int]
    stdout_tail: str = ""
    stderr_tail: str = ""
    error_hint: Optional[str] = None
    timed_out: bool = False
    cancelled: bool = False


@dataclass
class SmokeTestResult:
    tool_id: str
    passed: bool
    output: str = ""
    error_hint: Optional[str] = None