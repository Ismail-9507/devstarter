from __future__ import annotations

import threading
from typing import Any

from PySide6.QtCore import QThread, Signal

from core.adapters.base import OSAdapter
from core.detector import detect_all_tools, detect_tool
from core.doctor import run_all_smoke_tests
from core.models import InstallPlan, StepResult, ToolStatus
from core.runner import run_command


class ScanWorker(QThread):
    results_ready = Signal(object)  # list[ToolStatus]
    failed = Signal(str)

    def __init__(self, catalog: dict[str, Any], os_name: str, parent=None) -> None:
        super().__init__(parent)
        self.catalog = catalog
        self.os_name = os_name

    def run(self) -> None:
        try:
            statuses = detect_all_tools(self.catalog, os_name=self.os_name)
            self.results_ready.emit(statuses)
        except Exception as exc:
            self.failed.emit(str(exc))


class DoctorWorker(QThread):
    results_ready = Signal(object)  # list[SmokeTestResult]
    failed = Signal(str)

    def __init__(self, statuses: list[ToolStatus], parent=None) -> None:
        super().__init__(parent)
        self.statuses = statuses

    def run(self) -> None:
        try:
            results = run_all_smoke_tests(self.statuses)
            self.results_ready.emit(results)
        except Exception as exc:
            self.failed.emit(str(exc))


class InstallWorker(QThread):
    log_line = Signal(str)
    step_started = Signal(int, int, str)  # current_index, total_count, label
    finished_results = Signal(object)  # list[StepResult]

    def __init__(
        self,
        plan: InstallPlan,
        catalog: dict[str, Any],
        os_name: str,
        adapter: OSAdapter | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.plan = plan
        self.catalog = catalog
        self.os_name = os_name
        self.adapter = adapter
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()
        self.log_line.emit("[DevStarter] Cancelling active step...")

    def run(self) -> None:
        results: list[StepResult] = []
        total = len(self.plan.steps) + len(self.plan.vscode_extensions)
        completed = 0
        failed_tools: set[str] = set()
        succeeded_tools: list[str] = []

        for step in self.plan.steps:
            if self._cancel_event.is_set():
                self.log_line.emit("[DevStarter] Remaining steps skipped (cancelled).")
                break

            completed += 1
            self.step_started.emit(completed, total, step.label)

            if step.tool_id in failed_tools:
                self.log_line.emit(
                    f"[SKIP] {step.label} (previous step for '{step.tool_id}' failed)"
                )
                continue

            self.log_line.emit(f"\n=== [{completed}/{total}] {step.label} ===")
            result = run_command(
                step.command,
                label=step.label,
                on_line=self.log_line.emit,
                timeout=900,
                cancel_event=self._cancel_event,
            )
            results.append(result)

            if result.cancelled:
                self.log_line.emit(f"[CANCELLED] {step.label}")
                break

            if not result.success:
                failed_tools.add(step.tool_id)
                self.log_line.emit(f"[FAILED] {step.label} — {result.error_hint or ''}")
                continue

            self.log_line.emit(f"[OK] {step.label}")
            if step.tool_id not in succeeded_tools:
                succeeded_tools.append(step.tool_id)

            if self.adapter is not None and step.env_add_path:
                path_res = self.adapter.add_to_path(
                    step.env_add_path, backup=True, prepend=False
                )
                self.log_line.emit(f"[PATH] {path_res.message}")

            if self.adapter is not None and step.env_set:
                for key, val in step.env_set.items():
                    env_res = self.adapter.set_env_var(key, val, backup=True)
                    self.log_line.emit(f"[ENV] {env_res.message}")

        if self.adapter is not None and not self._cancel_event.is_set():
            for tool_id in succeeded_tools:
                if tool_id in failed_tools:
                    continue
                status = detect_tool(
                    tool_id, self.catalog["tools"][tool_id], os_name=self.os_name
                )
                for msg in self.adapter.post_install_hook(
                    tool_id, status.executable_path
                ):
                    self.log_line.emit(f"[HOOK] {msg}")
                if status.conflict_warning:
                    self.log_line.emit(f"[WARN] {tool_id}: {status.conflict_warning}")

        if self.plan.vscode_extensions and not self._cancel_event.is_set():
            vscode_status = detect_tool(
                "vscode", self.catalog["tools"]["vscode"], os_name=self.os_name
            )
            if not vscode_status.installed or not vscode_status.executable_path:
                self.log_line.emit(
                    "[SKIP] VS Code extensions skipped (VS Code CLI not detected)."
                )
            else:
                for ext_id in self.plan.vscode_extensions:
                    if self._cancel_event.is_set():
                        self.log_line.emit("[DevStarter] Extension installs cancelled.")
                        break
                    completed += 1
                    label = f"Install VS Code extension: {ext_id}"
                    self.step_started.emit(completed, total, label)
                    self.log_line.emit(f"\n=== [{completed}/{total}] {label} ===")
                    res = run_command(
                        [vscode_status.executable_path, "--install-extension", ext_id],
                        label=label,
                        on_line=self.log_line.emit,
                        timeout=300,
                        cancel_event=self._cancel_event,
                    )
                    results.append(res)
                    tag = "OK" if res.success else ("CANCELLED" if res.cancelled else "FAILED")
                    self.log_line.emit(f"[{tag}] {label}")
                    if res.cancelled:
                        break

        self.finished_results.emit(results)